"use strict";
const assert=require("node:assert/strict");
const {projectSourceCards}=require("../../desktop/src/full-chat.cjs");
const fail=e=>{throw new Error(e)};
const a={title:"原文",heading_path:["第一条"],text:"😀同一条文。",highlights:[{start:1,end:3,text:"同一"}],
  rank_group:"primary",doc_id:"D",version_id:"V1",section_id:"S"};
for(const guest of [true,false]){
 const parse=rows=>projectSourceCards(rows,{guest,fail});
 const cards=parse([a,{...a,version_id:"V2"}]);assert.equal(cards.length,2);
 assert.deepEqual(cards.map(x=>x.version_id),["V1","V2"]);assert.deepEqual(cards[0].highlights,a.highlights);
 const old={...a};for(const k of ["doc_id","version_id","section_id"]) delete old[k];
 assert.equal(parse([old])[0].title,"原文");assert.throws(()=>parse([{...old,version_id:"V3"}]));
 assert.throws(()=>parse([{...a,doc_id:"xx\n"}]));assert.throws(()=>parse(Array(9).fill(a)));
}
console.log("OK guest and signed card identity, legacy, code-point span and bounds");
