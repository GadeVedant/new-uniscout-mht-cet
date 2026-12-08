/**
 * PharmacyRecommendationService
 * Identical filtering logic to engineering RecommendationService but:
 *  - Uses pharmacyDataService (pharmacy-only CSV data)
 *  - Uses pharmacyCategoryMap (covers B/D Pharmacy category codes)
 *  - ML enrichment using the pharmacy-specific model (exam_type: 'pharma')
 *    with graceful fallback when the pharmacy model is not yet trained
 */
import { randomUUID } from 'crypto';
import { pharmacyDataService } from './pharmacyDataService.js';
import { pharmacyCategoryMatches } from '../utils/pharmacyCategoryMap.js';
import { cutoffTrendService } from './cutoffTrendService.js';
import { mlServiceClient, type MLPredictionRequest } from './mlServiceClient.js';
import { get as cacheGet, set as cacheSet } from './mlPredictionCache.js';
import logger from '../utils/logger.js';
import type { RecommendationRequest, CollegeRecommendation, CollegeData } from '../types/index.js';

// Cached pharmacy model version — fetched at first successful ML call
let _pharmacyModelVersion: string | null = null;
let _pharmacyMLInitialised = false;

class PharmacyRecommendationService {

  /**
   * Initialise: attempt to fetch pharmacy model version from ML service.
   * Non-blocking — if pharmacy model isn't trained yet, ML enrichment is
   * silently skipped and falls back to rule-based bands.
   */
  async init(): Promise<void> {
    _pharmacyModelVersion = await mlServiceClient.getModelVersion();
    _pharmacyMLInitialised = true;
    if (_pharmacyModelVersion) {
      logger.info(`PharmacyRecommendationService: pharmacy ML model version = ${_pharmacyModelVersion}`);
    } else {
      logger.warn('PharmacyRecommendationService: ML service unavailable at startup, pharmacy ML enrichment disabled');
    }
  }

  async getRecommendations(request: RecommendationRequest): Promise<{
    recommendations: CollegeRecommendation[];
    locationFallback: boolean;
  }> {
    const requestId = randomUUID();
    const { percentile, year, capRound, category, branchPreference, location } = request;
    logger.info(`Pharmacy recommendation: percentile=${percentile}, year=${year}, capRound=${capRound}, category=${category}, branch=${branchPreference}, requestId=${requestId}`);

    // Word-boundary location match (same as engineering)
    const matchesLocTerm = (field: string, term: string): boolean =>
      field === term ||
      field.startsWith(term + ' ') ||
      field.endsWith(' ' + term) ||
      field.includes(' ' + term + ' ');

    // ── Rule-based filter ────────────────────────────────────────────────────
    const sourceData = year
      ? pharmacyDataService.getAllYearsData().filter(c => c.year === year)
      : pharmacyDataService.getAllYearsData();

    const applyFilters = (withLocation: boolean) =>
      sourceData.filter(c => {
        if (capRound && c.capRound !== capRound) return false;
        if (category && !pharmacyCategoryMatches(c.category, category)) return false;
        if (branchPreference) {
          const pref   = branchPreference.toLowerCase().trim();
          const branch = c.branchName.toLowerCase().trim();
          if (branch !== pref && !branch.includes(pref) && !pref.includes(branch)) return false;
        }
        if (withLocation && location) {
          const locs = location.split(',').map(l => l.trim().toLowerCase()).filter(Boolean);
          if (locs.length > 0) {
            const cLoc  = c.location.toLowerCase();
            const cDist = c.district.toLowerCase();
            if (!locs.some(l => matchesLocTerm(cLoc, l) || matchesLocTerm(cDist, l))) return false;
          }
        }
        return true;
      });

    const filtered = applyFilters(true);
    const locationFallback = false;

    const locList = location
      ? location.split(',').map(l => l.trim().toLowerCase()).filter(Boolean)
      : [];

    // ── Build recommendations ─────────────────────────────────────────────────
    const allRecs = [...filtered].map(c => this.buildRecommendation(c, percentile));

    // Dedup — keep lowest cutoff per college+branch+category
    const best = new Map<string, CollegeRecommendation>();
    for (const rec of allRecs) {
      const key = `${rec.code}|${rec.branch}|${rec.category}`;
      const existing = best.get(key);
      if (!existing || rec.cutoffPercentile < existing.cutoffPercentile) {
        best.set(key, rec);
      }
    }

    // ── Sort: location first → chance → cutoff desc ──────────────────────────
    const order = { High: 0, Medium: 1, Low: 2 };
    const recommendations = [...best.values()]
      .sort((a, b) => {
        const aInLoc = locList.length > 0
          ? locList.some(l => matchesLocTerm(a.location.toLowerCase(), l) || matchesLocTerm(a.district.toLowerCase(), l))
          : false;
        const bInLoc = locList.length > 0
          ? locList.some(l => matchesLocTerm(b.location.toLowerCase(), l) || matchesLocTerm(b.district.toLowerCase(), l))
          : false;
        if (aInLoc !== bInLoc) return aInLoc ? -1 : 1;
        const diff = order[a.admissionChance] - order[b.admissionChance];
        return diff !== 0 ? diff : b.cutoffPercentile - a.cutoffPercentile;
      })
      .slice(0, 50);

    // ── ML enrichment ────────────────────────────────────────────────────────
    await this.enrichWithML(recommendations, percentile, capRound, requestId);

    // ── Trend enrichment ─────────────────────────────────────────────────────
    for (const rec of recommendations) {
      const trend = cutoffTrendService.getTrend(rec.code, rec.branch, rec.category, rec.capRound);
      rec.cutoffTrend       = trend.cutoffTrend;
      rec.round2Opportunity = trend.round2Opportunity;
      rec.round2Delta       = trend.round2Delta;
      rec.avgPackage        = null;
      rec.highestPackage    = null;
    }

    logger.info(`Pharmacy: returning ${recommendations.length} results`);
    return { recommendations, locationFallback };
  }

  // ---------------------------------------------------------------------------
  // ML enrichment — mirrors engineering RecommendationService.enrichWithML
  // Uses exam_type: 'pharma' so the ML service routes to the pharmacy model.
  // ---------------------------------------------------------------------------
  private async enrichWithML(
    recommendations: CollegeRecommendation[],
    studentPercentile: number,
    capRound: string,
    requestId: string,
  ): Promise<void> {
    if (recommendations.length === 0) return;

    // Lazily fetch pharmacy model version on first call
    if (!_pharmacyMLInitialised) {
      _pharmacyModelVersion = await mlServiceClient.getModelVersion();
      _pharmacyMLInitialised = true;
    }
    if (!_pharmacyModelVersion) return; // ML service not available

    const modelVersion = _pharmacyModelVersion;
    const validCapRounds = new Set(['I', 'II', 'III']);
    const normalizedCapRound = validCapRounds.has(capRound) ? (capRound as 'I' | 'II' | 'III') : 'I';

    const mlRequests: MLPredictionRequest[] = recommendations.map(r => ({
      college_code:       r.code,
      branch_name:        r.branch,
      category:           r.category,
      cap_round:          normalizedCapRound,
      student_percentile: studentPercentile,
      exam_type:          'pharma',
      district:           r.district,
      // Supply the actual last-known cutoff so the ML model uses real
      // history (cutoff_t1) instead of the imputed group mean.
      // This is critical for GSCH/GOBCH categories that have sparse data.
      prior_cutoff:       r.cutoffPercentile > 0 ? r.cutoffPercentile : undefined,
    }));

    // Separate cache hits from misses
    const cacheMissIndices: number[] = [];
    const cacheMissRequests: MLPredictionRequest[] = [];

    mlRequests.forEach((req, i) => {
      const cached = cacheGet(req, modelVersion);
      if (cached) {
        this.applyMLResult(recommendations[i], cached);
      } else {
        cacheMissIndices.push(i);
        cacheMissRequests.push(req);
      }
    });

    if (cacheMissRequests.length === 0) return;

    try {
      const results = await mlServiceClient.predictBatch(cacheMissRequests, requestId);
      results.forEach((result, j) => {
        const i = cacheMissIndices[j];
        this.applyMLResult(recommendations[i], result);
        cacheSet(cacheMissRequests[j], modelVersion, result);
      });
    } catch (err: unknown) {
      // Graceful fallback — rule-based bands already set in buildRecommendation
      const code = (err && typeof err === 'object' && 'code' in err) ? (err as any).code : 'unknown';
      logger.warn('Pharmacy ML enrichment fallback', { request_id: requestId, code });
    }
  }

  private applyMLResult(rec: CollegeRecommendation, result: import('./mlServiceClient.js').MLPredictionResult): void {
    rec.p10 = result.p10;
    rec.p50 = result.p50;
    rec.p90 = result.p90;
    rec.admissionProbability     = result.admission_probability;
    rec.admissionProbabilityP10  = result.p10 != null ? Math.round(result.p10) : undefined;
    rec.admissionProbabilityP90  = result.p90 != null ? Math.round(result.p90) : undefined;
    rec.confidenceLabel          = result.confidence_label;
    rec.topFactors               = result.top_factors;

    // If the ML predicted cutoff (p50) diverges from the actual historical
    // cutoff by more than 5%ile, the ML model is working from bad features
    // (e.g. GSCH sparse data, cold-start imputation). In that case, use the
    // actual cutoff to compute admission band so we don't mislead the student.
    const actualCutoff = rec.cutoffPercentile ?? 0;
    const mlP50        = result.p50 ?? actualCutoff;
    const mlDiverged   = Math.abs(mlP50 - actualCutoff) > 5;

    if (result.fallback_reason || mlDiverged) {
      const diff = rec.percentileDifference ?? 0; // percentileDifference = student - actual cutoff
      rec.admissionBand = diff >= 10 ? 'Safe' : diff >= 5 ? 'Likely' : diff >= 0 ? 'Moderate' : 'Risky';
      if (mlDiverged && !result.fallback_reason) {
        // Keep ML p50 visible in the UI but flag that band is from actual data
        rec.confidenceLabel = 'Low confidence (estimated)';
      }
    } else {
      rec.admissionBand = result.admission_band as 'Safe' | 'Likely' | 'Moderate' | 'Risky';
    }

    if (rec.admissionBand === 'Safe' || rec.admissionBand === 'Likely') rec.admissionChance = 'High';
    else if (rec.admissionBand === 'Moderate') rec.admissionChance = 'Medium';
    else rec.admissionChance = 'Low';
  }

  private buildRecommendation(college: CollegeData, percentile: number): CollegeRecommendation {
    const diff   = parseFloat((percentile - college.cutoffPercentile).toFixed(2));
    const chance: 'High' | 'Medium' | 'Low' = diff >= 10 ? 'High' : diff >= 0 ? 'Medium' : 'Low';
    return {
      id:                   `${college.collegeCode}-${college.branchName}-${college.category}`,
      name:                 college.collegeName,
      code:                 college.collegeCode,
      branch:               college.branchName,
      branchCode:           '',
      location:             college.location,
      district:             college.district,
      category:             college.category,
      cutoffPercentile:     college.cutoffPercentile,
      percentileDifference: diff,
      collegeType:          college.collegeType,
      fees:                 'N/A',
      seats:                college.intake ?? 0,
      admissionChance:      chance,
      capRound:             college.capRound,
      year:                 college.year,
      estimatedCutoff:      (college as any).estimatedCutoff,
    };
  }
}

export const pharmacyRecommendationService = new PharmacyRecommendationService();
