import json,sys,glob
f=sorted(glob.glob('eval2/results/%s_*.jsonl'%sys.argv[1]))[-1]
Q={q['id']:q for q in json.load(open('eval2/questions4.json'))['questions']}
lo,hi=int(sys.argv[2]),int(sys.argv[3]); n=int(sys.argv[4]) if len(sys.argv)>4 else 450
for r in [json.loads(l) for l in open(f)][lo:hi]:
    q=Q[r['id']]; a=r['answer'].replace('\n',' ')
    auto=[any(k in a for k in x['any']) for x in q['facts']]
    print(f"## {q['id']} {q['question']}\n 기대: {q['expect'][:150]}\n 금지: {q['forbid']}\n 답: {a[:n]}\n 자동:{auto} 출처수:{len(r['sources'])}\n")
