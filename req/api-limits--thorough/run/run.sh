cd api
HYPOTHESIS_PROFILE=thorough python -m pytest -q -n 4 --dist worksteal --tb=short tests/test_api_input_limits.py tests/test_money.py tests/test_simulation_uk_properties.py \
  "tests/test_household_calculator.py::test_the_head_does_not_depend_on_the_order_people_are_listed_in" \
  "tests/test_drawdown_us.py::test_income_with_the_draw_is_capped_at_25_million" "tests/test_drawdown_us.py::test_each_medicare_marker_carries_its_own_lines_step" \
  "tests/test_drawdown_us.py::test_whatever_conversion_we_accept_leaves_enough_for_the_minimum" "tests/test_drawdown_us.py::test_every_draw_is_asked_for_at_a_whole_cent_and_shown_once"
