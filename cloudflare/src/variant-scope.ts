import type { Retrieved } from './rag'

const normalize=(value:string)=>value.normalize('NFD').replace(/\p{M}/gu,'').toLowerCase().replace(/đ/g,'d')
const markers=(value:string)=>[...normalize(value).matchAll(/\b(type|level|version|loai|kieu|cap|phien ban)\s+([0-9]+(?:\.[0-9]+)*)\b/gu)]
const kind=(mark:string)=>['type','loai','kieu'].includes(mark)?'type':['level','cap'].includes(mark)?'level':'version'
export function comparesVariants(q:string) {
  const groups=new Map<string,Set<string>>()
  for(const [,label,value] of markers(q)){
    const family=kind(label)
    if(!groups.has(family))groups.set(family,new Set())
    groups.get(family)!.add(value)
  }
  return [...groups.values()].some(values=>values.size>1)
}
const ignore=new Set('type level version loai kieu cap phien ban lich su nhu the nao gi la nhu trong cho duoc luu cach how does work data va'.split(' '))

/** Drop sibling variants only with explicit matching family evidence in the same document. */
export function scopeCuratedVariant(q:string,chunks:Retrieved[]) {
  const normalized=normalize(q)
  if(/\b(?:so sanh|khac nhau|versus|compare|difference|vs)\b/u.test(normalized))return chunks
  const query=markers(q)
  if(query.length!==1)return chunks
  const [,label,value]=query[0]
  const family=kind(label)
  const queryTerms=new Set((normalized.match(/[a-z]{3,}/g)??[]).filter(x=>!ignore.has(x)))
  const describe=(chunk:Retrieved)=>{
    const label=normalize(chunk.title+' '+(chunk.heading??''))
    const terms=(label.match(/[a-z]{3,}/g)??[]).filter(x=>!ignore.has(x))
    const values=markers(label).filter(x=>kind(x[1])===family).map(x=>x[2])
    return {chunk,values,overlap:terms.some(x=>queryTerms.has(x))}
  }
  const all=chunks.map(describe)
  const same=all.filter(x=>x.overlap&&x.values.includes(value))
  if(!same.length)return chunks
  const related=new Set(same.map(x=>x.chunk.source))
  const exact=new Set(same.map(x=>x.chunk.chunk_id))
  const kept=all.filter(x=>!exact.has(x.chunk.chunk_id)
    &&!(related.has(x.chunk.source)&&x.overlap&&x.values.length>0&&!x.values.includes(value)))
  return [...same.map(x=>x.chunk),...kept.map(x=>x.chunk)]
}
