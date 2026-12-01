import { motion } from 'motion/react';
import { useNavigate } from 'react-router-dom';
import { ArrowLeft, Sparkles, BookOpen, Award, Users, Clock, Zap, GraduationCap } from 'lucide-react';

interface ComingSoonProps {
  portalType?: 'mht-cet' | 'ssc' | string;
  title?: string;
  subtitle?: string;
  backRoute?: string;
  onBack?: () => void;
}

export function ComingSoon({ portalType, title, subtitle, backRoute: backRouteProp }: ComingSoonProps) {
  const navigate = useNavigate();

  const displayTitle = title || (portalType === 'ssc' ? '10th SSC / Diploma' : 'MHT CET');
  const displaySubtitle = subtitle || (portalType === 'ssc'
    ? 'Junior college admissions for Arts, Commerce & Science'
    : 'Pharmacy college admissions for PCB students');

  const backRoute = backRouteProp || '/mht-cet';

  const features = [
    {
      icon: <BookOpen className="w-6 h-6 text-white" />,
      bg: 'from-pink-500 to-rose-600',
      shadow: 'shadow-pink-900/40',
      label: 'College Finder',
      desc: 'Explore top junior colleges across Maharashtra',
    },
    {
      icon: <Zap className="w-6 h-6 text-white" />,
      bg: 'from-violet-500 to-purple-700',
      shadow: 'shadow-purple-900/40',
      label: 'AI Predictions',
      desc: 'Get smart cutoff predictions based on your marks',
    },
    {
      icon: <Award className="w-6 h-6 text-white" />,
      bg: 'from-amber-400 to-orange-500',
      shadow: 'shadow-orange-900/40',
      label: 'Smart Ranking',
      desc: 'Compare colleges with data-driven insights',
    },
    {
      icon: <Users className="w-6 h-6 text-white" />,
      bg: 'from-cyan-500 to-teal-600',
      shadow: 'shadow-cyan-900/40',
      label: 'Peer Comparison',
      desc: 'See how your score stacks up with others',
    },
  ];

  return (
    <div className="min-h-screen flex flex-col relative z-10 px-4 py-8 pt-[80px]">

      {/* Back button */}
      <div className="w-full max-w-3xl mx-auto mb-8">
        <motion.button
          onClick={() => navigate(backRoute)}
          className="flex items-center gap-2 px-5 py-2.5 bg-cyan-500/20 hover:bg-cyan-500/30 border border-cyan-400/40 rounded-xl text-cyan-300 hover:text-white transition-all text-sm font-medium w-fit"
          initial={{ opacity: 0, x: -20 }}
          animate={{ opacity: 1, x: 0 }}
          whileHover={{ x: -4 }}
        >
          <ArrowLeft className="w-4 h-4" />
          Back to Portal
        </motion.button>
      </div>

      {/* Hero section */}
      <div className="w-full max-w-3xl mx-auto flex flex-col items-center text-center mb-12">

        {/* Animated icon */}
        <motion.div
          className="relative mb-8"
          animate={{ y: [0, -10, 0] }}
          transition={{ duration: 3.5, repeat: Infinity, ease: 'easeInOut' }}
        >
          {/* Glow ring */}
          <div className="absolute inset-0 rounded-3xl bg-gradient-to-br from-pink-500 to-purple-600 blur-2xl opacity-40 scale-110" />
          <div className="relative w-28 h-28 rounded-3xl bg-gradient-to-br from-pink-500 to-purple-600 flex items-center justify-center shadow-2xl shadow-purple-900/50">
            <GraduationCap className="w-14 h-14 text-white" />
          </div>
          {/* Pulse badge */}
          <motion.span
            className="absolute -top-2 -right-2 w-8 h-8 bg-gradient-to-br from-orange-400 to-pink-500 rounded-full flex items-center justify-center text-white font-black text-sm shadow-lg"
            animate={{ scale: [1, 1.2, 1] }}
            transition={{ duration: 2, repeat: Infinity }}
          >
            !
          </motion.span>
        </motion.div>

        {/* Badge */}
        <motion.div
          className="flex items-center gap-2 px-4 py-1.5 rounded-full bg-purple-500/20 border border-purple-400/30 text-purple-300 text-sm font-medium mb-5"
          initial={{ opacity: 0, y: -10 }}
          animate={{ opacity: 1, y: 0 }}
          transition={{ delay: 0.1 }}
        >
          <Clock className="w-4 h-4" />
          Coming Soon
        </motion.div>

        {/* Title */}
        <motion.h1
          className="text-5xl md:text-6xl font-black mb-4 leading-tight"
          initial={{ opacity: 0, y: 15 }}
          animate={{ opacity: 1, y: 0 }}
          transition={{ delay: 0.2 }}
        >
          <span className="bg-gradient-to-r from-pink-400 via-purple-400 to-cyan-400 bg-clip-text text-transparent">
            {displayTitle}
          </span>
          <br />
          <span className="text-white text-4xl md:text-5xl">Portal</span>
        </motion.h1>

        {/* Subtitle */}
        <motion.p
          className="text-purple-200 text-lg md:text-xl mb-4 max-w-xl leading-relaxed"
          initial={{ opacity: 0, y: 10 }}
          animate={{ opacity: 1, y: 0 }}
          transition={{ delay: 0.25 }}
        >
          {displaySubtitle}
        </motion.p>

        <motion.p
          className="text-slate-400 text-sm md:text-base max-w-lg leading-relaxed"
          initial={{ opacity: 0, y: 10 }}
          animate={{ opacity: 1, y: 0 }}
          transition={{ delay: 0.3 }}
        >
          We're building something powerful. Exciting features and AI-driven college predictions are on the way. Stay tuned to{' '}
          <span className="text-cyan-400 font-semibold">Uniscout</span> for updates!
        </motion.p>
      </div>

      {/* Divider */}
      <motion.div
        className="w-full max-w-3xl mx-auto mb-8"
        initial={{ opacity: 0 }}
        animate={{ opacity: 1 }}
        transition={{ delay: 0.4 }}
      >
        <div className="flex items-center gap-4">
          <div className="flex-1 h-px bg-gradient-to-r from-transparent via-purple-500/40 to-transparent" />
          <div className="flex items-center gap-2 text-purple-400/60 text-xs font-medium uppercase tracking-widest">
            <Sparkles className="w-3 h-3" />
            What's coming
            <Sparkles className="w-3 h-3" />
          </div>
          <div className="flex-1 h-px bg-gradient-to-r from-transparent via-purple-500/40 to-transparent" />
        </div>
      </motion.div>

      {/* Feature cards */}
      <motion.div
        className="w-full max-w-3xl mx-auto grid grid-cols-2 md:grid-cols-4 gap-4"
        initial={{ opacity: 0, y: 20 }}
        animate={{ opacity: 1, y: 0 }}
        transition={{ delay: 0.5 }}
      >
        {features.map((f, i) => (
          <motion.div
            key={f.label}
            className="flex flex-col items-center gap-3 p-5 bg-white/5 border border-white/10 rounded-2xl hover:bg-white/8 hover:border-white/20 transition-all"
            initial={{ opacity: 0, y: 20 }}
            animate={{ opacity: 1, y: 0 }}
            transition={{ delay: 0.5 + i * 0.08 }}
            whileHover={{ y: -4 }}
          >
            <div className={`w-12 h-12 rounded-xl bg-gradient-to-br ${f.bg} flex items-center justify-center shadow-lg ${f.shadow}`}>
              {f.icon}
            </div>
            <span className="text-white text-sm font-bold text-center">{f.label}</span>
            <span className="text-slate-400 text-xs text-center leading-relaxed">{f.desc}</span>
          </motion.div>
        ))}
      </motion.div>

    </div>
  );
}
