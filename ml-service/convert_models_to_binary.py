#!/usr/bin/env python
"""Convert LightGBM text models to binary format for faster loading."""
import os
os.environ['LIGHTGBM_VERBOSITY'] = '-1'

import lightgbm as lgb
from pathlib import Path

model_dir = Path("models")

# Engineering models
eng_models = ["lgbm_p10.txt", "lgbm_p50.txt", "lgbm_p90.txt"]
print("Converting engineering models...")
for model_file in eng_models:
    model_path = model_dir / model_file
    binary_path = model_dir / model_file.replace(".txt", ".bin")
    
    print(f"  Loading {model_file}... (this may take a while with verbose output)")
    model = lgb.Booster(model_file=str(model_path))
    
    print(f"  Saving as binary to {binary_path.name}...")
    model.save_model(str(binary_path))
    
    print(f"  ✅ {model_file} → {binary_path.name}")

# Pharmacy models
pharma_dir = model_dir / "pharmacy"
pharma_models = ["lgbm_p10.txt", "lgbm_p50.txt", "lgbm_p90.txt"]
print("\nConverting pharmacy models...")
for model_file in pharma_models:
    model_path = pharma_dir / model_file
    if not model_path.exists():
        print(f"  ⚠ Skipping {model_file} (not found in pharmacy/)")
        continue
        
    binary_path = pharma_dir / model_file.replace(".txt", ".bin")
    
    print(f"  Loading pharmacy/{model_file}... (this may take a while with verbose output)")
    model = lgb.Booster(model_file=str(model_path))
    
    print(f"  Saving as binary to {binary_path.name}...")
    model.save_model(str(binary_path))
    
    print(f"  ✅ pharmacy/{model_file} → {binary_path.name}")

print("\n✅ All models converted to binary format!")
print("\nNow update predictor.py to load .bin files instead of .txt files")
