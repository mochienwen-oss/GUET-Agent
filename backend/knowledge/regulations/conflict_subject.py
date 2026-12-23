"""Indexed source annotations apply to the rule being asked about, not the entire PDF."""
import re,unicodedata

# Each registered conflict is reviewed corpus metadata; categories are predicates on its
# object/rank, not a list of user questions. Source anchors point to immutable table cells.
_RULES={
 'X1':((r'科研训练|科训',r'(?:第|排|排名)?(?:十|10)(?:名|位|$|[，,。的])|排名.{0,3}(?:十|10)'),(r'前5名.*第6-10名.*10名及之后',r'国家级、省级.*结题验收.*25.*10')),
 'X2':((r'大创|大学生创新创业项目',r'国家级',r'(?:第|排|排名).{0,3}(?:五|5)'),(r'国家级大学生创新创业项目立项并结题',r'国家级大创项目结题')),
 'X3':((r'计算机|NCRE',r'二级|2级'),(r'全国计算机等级考试二级考试',)),
 'X4':((r'知网|万方|维普',r'第二作者|第2作者|二作'),(r'知网、万方、维普收录',r'第二作者.*知网收录')),
 'X5':((r'实用新型|外观设计',r'授权',r'第三|第3|三作|排.*[三3]'),(r'实用新型、外观设计专利授权',r'授权实用新型专利')),
 'X6':((r'B类',r'二等',r'(?:第|排).{0,3}[三3]'),(r'B类竞赛.*二等奖',)),
 'X7':((r'短期',r'培训|实训',r'分|积分'),(r'参加短期创新创业实训班',r'参加XX短期培训')),
 'X8':((r'桂志愿|志愿(?:者)?(?:服务)?时[长数]',r'分|上限|计'),(r'桂志愿.*平台志愿服务时长',))
}

def _norm(s):
 return re.sub(r'\s+','',unicodedata.normalize('NFKC',s)).casefold()

def matches(code,question):
 if not question:return False
 pattern=_RULES.get(code)
 return bool(pattern and all(re.search(p,_norm(question),re.I) for p in pattern[0]))

def highlights(code,body):
 out=[];at=0
 for line in body.splitlines(True):
  span=line.rstrip('\r\n')
  if any(re.search(p,_norm(span),re.I) for p in _RULES[code][1]):
   # Keep an actual contiguous original region within the desktop popup limit.
   part=span[:160];out.append({'start':at,'end':at+len(part),'text':part})
  at+=len(line)
 return out
