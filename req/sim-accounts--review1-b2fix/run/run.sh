cd api
python $RUN/d.py
python $RUN/rate.py
cp eggnest/simulation.py /tmp/s.py
sed -i 's/effective_rate = float(np.median(yearly_tax_rate\[:, year\]))/effective_rate = total_tax \/ (total_income + withdrawal)/' eggnest/simulation.py; echo MUTANT; python $RUN/rate.py
cp /tmp/s.py eggnest/simulation.py
sed -i 's/needed = net_need + estimated_taxes > 0/needed = net_need + estimated_taxes >= 0.01/' eggnest/simulation.py; grep -n "needed = " eggnest/simulation.py
echo TOLERANCE; python $RUN/a.py
python -m pytest tests/test_simulation_correctness.py -n 4 --dist worksteal -q --tb=short | tail -3
