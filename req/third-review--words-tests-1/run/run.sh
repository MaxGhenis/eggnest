set +e
ROOT=$PWD
cp -r api/eggnest /tmp/api_new; cp -r app/src /tmp/app_new; cp api/main.py /tmp/main_new.py
rapi(){ rm -rf $ROOT/api/eggnest; cp -r /tmp/api_new $ROOT/api/eggnest; cp /tmp/main_new.py $ROOT/api/main.py; }
rapp(){ rm -rf $ROOT/app/src; cp -r /tmp/app_new $ROOT/app/src; }
T="tests/test_second_review.py tests/test_simulation_uk_properties.py::test_real_and_lifetime_figures_pair_each_path"
W="tests/test_holdings.py tests/test_holdings_order.py tests/test_leftover_balances.py tests/test_zero_savings.py tests/test_core_us_retirement.py"
P(){ echo "##### API $1"; (cd $ROOT/api; python -m pytest -q -p no:cacheprovider --no-header -n 4 $2 2>&1 | grep -E "^FAILED|^ERROR|passed|failed" | cut -c1-230 | tail -${3:-40}); }
P "head" "$T"
P "head wider" "$W"
for f in holdings models models_uk programs simulation_uk; do cp $RUN/old/api/eggnest/$f.py api/eggnest/$f.py; P "old $f only" "$T" 12; rapi; done
cp $RUN/old/api/eggnest/simulation.py api/eggnest/; cp $RUN/old/api/eggnest/holdings.py api/eggnest/; P "old simulation+holdings" "$T"; rapi
cp $RUN/old/api/eggnest/simulation.py api/eggnest/; P "old simulation only" "$T"; rapi
sed -i 's/if is_money(total)}/if total > 0}/' api/eggnest/holdings.py; grep -n "total > 0}" api/eggnest/holdings.py; P "drawn = total>0" "$T $W"; rapi
sed -i 's/savings = 0.0 if p.holdings else p.total_capital/savings = p.total_capital/' api/eggnest/simulation.py; grep -n "savings = p.total" api/eggnest/simulation.py; P "savings = total_capital" "$T $W" 10; rapi
echo "##### F20 api"; (cd /tmp; mkdir f20; tar xzf $RUN/f20.tar.gz -C f20); rm -rf api/eggnest; cp -r /tmp/f20/api/eggnest api/eggnest; cp /tmp/f20/api/main.py api/main.py
P "f20a3f3a with head tests" "tests/test_second_review.py" 60; rapi
(cd api; python $RUN/t.py head 2>&1 | tee $OUT/t.txt)
for f in $(cd $RUN/old/api/eggnest; ls *.py); do cp $RUN/old/api/eggnest/$f api/eggnest/; done
(cd api; python $RUN/t.py old 2>&1 | tee $OUT/t_old.txt); rapi
cd $ROOT/app; bun install --frozen-lockfile >/dev/null 2>&1
F="src/app/simulator/page.test.tsx src/components/simulator/ResultsPanel.test.tsx src/lib/simulatorUtils.test.ts src/lib/uk-outcome.test.ts src/lib/validation.test.ts"
V(){ echo "##### APP $1"; (cd $ROOT/app; NO_COLOR=1 timeout 170 bunx vitest run $2 --reporter=verbose 2>&1 | grep -E "^ *(×|✗|FAIL)|Tests |Test Files|PROBE|Error:" | cut -c1-260 | sort -u | tail -45); }
V head "$F"
for f in components/simulator/ResultsPanel.tsx lib/simulatorUtils.ts lib/uk-outcome.ts lib/validation.ts; do cp $RUN/old/app/src/$f src/$f; V "old $f" "$F"; rapp; done
cp $RUN/probe.tsx src/app/simulator/probe.test.tsx; V probe src/app/simulator/probe.test.tsx; rapp
rm -rf src; cp -r /tmp/f20/app/src src; for t in $F; do cp /tmp/app_new/${t#src/} $t; done; V "f20a3f3a with head tests" "$F"; rapp
exit 0
