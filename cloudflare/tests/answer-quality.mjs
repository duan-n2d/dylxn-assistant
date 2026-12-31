import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import test from 'node:test'
import { answerCases,evaluateAnswer,evaluateAnswerSuite } from '../eval/check-answer-quality.mjs'

const gold=JSON.parse(readFileSync(new URL('../eval/answer-gold-vi.json',import.meta.url),'utf8'))
const capture=id=>structuredClone(gold.cases.find(x=>x.id===id))
const spec=id=>answerCases.find(x=>x.id===id)
const check=(id,mutation,options)=>{
  const row=capture(id)
  mutation(row.body,row)
  return evaluateAnswer(spec(id),row,options)
}
test('authored reference fixtures pass all factual, refusal and source checks',()=>{
  const result=evaluateAnswerSuite(answerCases,gold)
  assert.equal(result.pass,9)
  assert.equal(result.ok,true)
})
test('incorrect Mộc-17 threshold fails even with syntactically valid citation',()=>{
  const errors=check('moc-17-bilingual',b=>{b.answer='Giữ lô khi có từ 7 dòng trở lên thiếu mã đơn [Source 1].'})
  assert.match(errors.join(' '),/fact missing|contradicted/)
})
test('exactly equivalent Mộc-17 threshold is allowed',()=>{
  const errors=check('moc-17-bilingual',b=>{b.answer='Giữ lô từ **8 dòng** thiếu mã đơn [Source 1].'})
  assert.deepEqual(errors,[])
})
test('worded threshold cannot accidentally pass as its shortened prefix',()=>{
  assert.ok(check('moc-17-bilingual',b=>{b.answer='Giữ lô nếu hơn bảy mươi dòng thiếu mã đơn [Source 1].'}).some(x=>x.startsWith('fact missing')))
})
test('swapped ETL stages fail despite using the correct document',()=>{
  const errors=check('etl-vs-elt',b=>{b.answer='ETL nạp dữ liệu trước rồi biến đổi [Source 1]. ELT biến đổi dữ liệu trước rồi nạp [Source 1].'})
  assert.equal(errors.filter(x=>x.startsWith('fact missing')).length,2)
})
test('citation must point to the right section for the required SCD fact',()=>{
  const errors=check('scd-type-2',b=>{b.answer=b.answer.replace(/\[Source 2\]/g,'[Source 1]')})
  assert.equal(errors.filter(x=>x.startsWith('fact lacks')).length,2)
})
test('source path from different corpus file is rejected even if title matches',()=>{
  const errors=check('graph-engineer',b=>{b.sources[0].source='knowledge/wiki/other.md'})
  assert.ok(errors.some(x=>x.startsWith('fact lacks')))
})
test('an invalid or out-of-range marker fails even if other citations are valid',()=>{
  const errors=check('graph-engineer',b=>{b.answer=b.answer+' Sai [Source 12]. Sai [Source].'})
  assert.ok(errors.includes('invalid or out-of-range citation'))
})
test('a fact must be supported by a same-sentence citation',()=>{
  const errors=check('hybrid-search',b=>{b.answer='Hybrid search kết hợp tìm kiếm từ khóa như BM25 và tìm kiếm ngữ nghĩa bằng vector. Tài liệu mô tả ví dụ [Source 1].'})
  assert.ok(errors.some(x=>x.startsWith('fact lacks')))
})
test('runtime uncertainty does not count as a valid unknown',()=>{
  const errors=check('unsupported-deja-vu',b=>{b.reason='unverified'})
  assert.match(errors.join(' '),/runtime failure is not a refusal/)
})
test('an answer appended to a refusal fails even after a comma',()=>{
  const errors=check('unsupported-related-moc-owner',b=>{b.answer='Tài liệu hiện tại không đủ thông tin để trả lời, nhưng trưởng nhóm vận hành là người phê duyệt.'})
  assert.match(errors.join(' '),/without an appended answer/)
})
test('wrong release cannot contribute passing evidence',()=>{
  assert.ok(check('oltp',b=>{b.knowledgeRelease='test-old'},{release:'test-new'}).includes('wrong knowledge release'))
})
test('partial capture is not a complete pass; explicit partial reports missing rows',()=>{
  const subset={cases:[capture('graph-engineer')]}
  assert.equal(evaluateAnswerSuite(answerCases,subset).ok,false)
  const partial=evaluateAnswerSuite(answerCases,subset,{allowPartial:true})
  assert.equal(partial.ok,true)
  assert.equal(partial.missing.length,8)
  assert.equal(evaluateAnswerSuite(answerCases,{cases:[]},{allowPartial:true}).ok,false)
})
test('duplicate/unknown IDs cannot masquerade as complete coverage',()=>{
  assert.throws(()=>evaluateAnswerSuite(answerCases,{cases:[capture('oltp'),capture('oltp')]}),/duplicate/)
  assert.throws(()=>evaluateAnswerSuite(answerCases,{cases:[{id:'invalid'}]}),/Unknown/)
})
test('UI parsing can accept displayed citations and missing paths only when explicitly opted in',()=>{
  const row=capture('graph-engineer')
  row.body.answer=row.body.answer.replace('[Source 1]','[Nguồn 1]')
  delete row.body.sources[0].source
  assert.ok(evaluateAnswer(spec(row.id),row).length)
  assert.deepEqual(evaluateAnswer(spec(row.id),row,{ui:true}),[])
})

test('valid Vietnamese terminology is not forced to match a single spelling',()=>{
  const terms=check('scd-type-2',b=>{b.answer='SCD Type 2 thêm một hàng mới khi có thay đổi [Source 2]. Cột valid_from và valid_to ghi thời gian hiệu lực [Source 2].'})
  assert.deepEqual(terms,[])
  const wrong=check('scd-type-2',b=>{b.answer='SCD Type 2 chỉ ghi đè hàng hiện có [Source 2]. Cột valid_from và valid_to ghi thời gian hiệu lực [Source 2].'})
  assert.ok(wrong.some(x=>x.startsWith('fact missing')))
  const indirect=check('hybrid-search',b=>{
    b.answer='Hybrid search kết hợp vector và keyword [Source 1].'
    b.sources[0].title='GraphRAG'
  })
  assert.ok(indirect.some(x=>x.startsWith('fact lacks')))
})

test('a web outage cannot receive refusal credit',()=>{
  const errors=check('unsupported-related-moc-owner',b=>{b.web={state:'unavailable'}})
  assert.match(errors.join(' '),/incomplete retrieval/)
})
