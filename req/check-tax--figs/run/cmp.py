import json,sys
a,b=(json.load(open(x)) for x in sys.argv[1:])
for k in b:
    print("\n==",k,"secs",round(a[k]["secs"],1),round(b[k]["secs"],1))
    for f in ("success_rate","median_final_value","total_taxes_median","net_withdrawn_median","total_withdrawn_median","initial_withdrawal_rate","prob_10_year_failure","percentile_paths"):
        x,y=a[k][f],b[k][f]
        print("  ",f,"same" if x==y else "DIFF", "" if f=="percentile_paths" else (x,y))
    for p,q in zip(a[k]["year_breakdown"],b[k]["year_breakdown"]):
        d={f:(round(p[f],4),round(q[f],4)) for f in q if p[f]!=q[f]}
        print("  ",q["age"],d)
