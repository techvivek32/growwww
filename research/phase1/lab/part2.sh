#!/bin/zsh
# Runs every Part 2 follow-up once compare_v3 has written its caches. Logs in exp/phase1/*.out
cd ~/.mnha-lab/lab
until grep -q "COMPARE_DONE" exp/phase1/compare_v3.out 2>/dev/null; do sleep 20; done
F() { grep -v -i "warn\|np\.\|out\[\|sc\[" ; }
for s in "1,2" "3,4" "5,6" "7,8" "9,10"; do
  (SEEDS=$s OUT=refit_v3_${s/,/_}.json ./run.sh exp/phase1/refit_v3.py 2>&1 | F > exp/phase1/refit_v3_${s/,/_}.out) &
done
(./run.sh exp/phase1/detail_v3.py 2>&1 | F > exp/phase1/detail_v3.out) &
(SEEDS=none OUT=stability_b.json ./run.sh exp/phase1/stability.py 2>&1 | F > exp/phase1/stability_b.out) &
(./run.sh exp/phase1/honest.py 2>&1 | F > exp/phase1/honest.out; ./run.sh exp/phase1/costs.py 2>&1 | F > exp/phase1/costs.out) &
wait
echo PART2_DONE
