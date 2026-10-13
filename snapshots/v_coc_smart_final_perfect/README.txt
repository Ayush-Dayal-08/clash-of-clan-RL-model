SNAPSHOT: v_coc_smart_final_perfect
DATE: 2026-10-13 16:45 IST
DESCRIPTION:
This is the verified, 100% working baseline state of the Clash of Clans Builder Base AutoClicker.
Features included and working in this build:
1. Dynamic Battle Watcher (WATCH Mode) covering:
   - Early loss detection (<55s) -> Return Home -> Restart
   - Normal battle progression (~50s) -> Fast-Forward button (White text targeting) -> 4x speed
   - Early 3-star win (<55s) -> Direct jump to Stage 2
2. Stage 2 Troop Win Priority Rule:
   - Purple troop [201, 69, 255] priority overrides Return Home green grass false-positives
3. Anti-detection mouse curves (Bezier + overshoot + Gaussian jitter)
4. Full IF / ELIF / ELSE branching and multi-pixel checking
5. Sequences baseline:
   - "coc smart final.json" (primary active config)
   - "d try1.json" (branched for drag implementation)

HOW TO REVERT TO THIS EXACT STATE:
Simply copy all .py files and the sequences folder from this directory back to the root bluestacks directory:
  Copy-Item -Path "snapshots\v_coc_smart_final_perfect\*.py" -Destination "." -Force
  Copy-Item -Path "snapshots\v_coc_smart_final_perfect\sequences\*" -Destination "sequences\" -Recurse -Force
