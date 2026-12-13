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

/** Exact same-chapter contrasts use both explicit lead passages or do not shortcut. */
export function directVariantContrast<T extends {source:string;title:string;heading:string|null;content:string}>(question:string,candidates:T[]) {
  const q=normalize(question).replace(/[?.!,]+$/g,'').replace(/\s+/g,' ').trim()
  const match=q.match(/^so sanh (.+?) (?:voi|va|vs) (.+)$/u)
  if(!match)return []
  const sides=match.slice(1).map(phrase=>{
    const found=markers(phrase)
    if(found.length!==1)return null
    const m=found[0],topic=phrase.replace(m[0],'').trim()
    return {family:kind(m[1]),index:m[2],topic}
  })
  const [left,right]=sides
  if(!left||!right||left.family!==right.family||left.index===right.index||!left.topic||right.topic&&left.topic!==right.topic
    ||!(/^[a-z]{2,20}(?: [a-z]{2,20}){0,2}$/u.test(left.topic)))return []
  const options=[left,right].map(side=>candidates.flatMap(row=>{
    if(!row.source.startsWith('knowledge/')||row.heading)return []
    const title=' '+normalize(row.title).replace(/[^a-z0-9. ]/g,' ')+' '
    if(!title.includes(' '+left.topic+' '))return []
    const tag=markers(title)
    if(tag.length!==1||kind(tag[0][1])!==side.family||tag[0][2]!==side.index)return []
    const lead=row.content.trim().split(/\r?\n\s*\r?\n/)[0]
    if(lead.length<60||lead.length>420||/[\r\n<>]|\[\s*(?:source|nguồn)\b/iu.test(lead))return []
    const first=normalize(lead).replace(/^[^a-z0-9]+/u,'')
    const signature=markers(first)
    if(!signature.length||signature[0][2]!==side.index||kind(signature[0][1])!==side.family
       ||!first.startsWith(signature[0][0]))return []
    let text=lead.replace(/^\*\*[^*]+\?\*\*\s+/u,'').replace(/\*\*([^*]+)\*\*/g,'$1')
    // A trailing colon often introduces a code block that is not in the lead.
    if(text.endsWith(':')){
      const sentences=Array.from(new Intl.Segmenter('vi',{granularity:'sentence'}).segment(text))
      if(sentences.length>1)text=sentences.slice(0,-1).map(x=>x.segment).join('').trimEnd()
    }
    return [{row,text}]
  }))
  const paths=new Set(options[0].filter(a=>options[1].some(b=>b.row.source===a.row.source)).map(a=>a.row.source))
  if(paths.size!==1)return []
  const path=[...paths][0]
  const same=options.map(items=>items.filter(x=>x.row.source===path))
  if(same.some(items=>new Set(items.map(x=>x.text)).size!==1))return []
  return same.map(items=>items[0])
}
