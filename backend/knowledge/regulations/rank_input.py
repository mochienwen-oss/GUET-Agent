"""A bounded view only for cross-encoder scoring. Original sections and citations are not changed."""
import re

def projected(q,passages):
 from knowledge.regulations.public_evidence import _terms
 from collections import Counter
 import math
 terms={t for t in _terms(q) if len(t)>=2 and t not in {'学校','学生','有关','课程','什么','要求','规定','哪些','哪些是','多少'}}
 if not terms:return passages
 output=[]
 for text in passages:
  lines=text.splitlines()
  rows=[(i,line) for i,line in enumerate(lines) if line.lstrip().startswith('|') and not re.fullmatch(r'[\s|:-]+',line)]
  if len(text)<780 or len(rows)<5:output.append(text);continue
  df=Counter(t for t in terms for i,line in rows if t in line)
  scores=[(sum(min(4,len(t))*math.log1p(len(rows)/(1+df[t])) for t in terms if t in line),i) for i,line in rows]
  ranked=[i for sc,i in sorted(scores,key=lambda v:(-v[0],v[1])) if sc>0][:3]
  if not ranked:output.append(text);continue
  keep=set(range(min(5,len(lines))))|{rows[0][0]}
  for i in ranked:
   keep.update(range(max(0,i-1),min(len(lines),i+2)))
   top=i
   while top and lines[top-1].lstrip().startswith('|'):top-=1
   keep.add(top)
   if top:keep.add(top-1)
  candidate='\n'.join(lines[i] for i in sorted(keep) if lines[i].strip())
  output.append(candidate if len(candidate)<0.8*len(text) else text)
 return output
