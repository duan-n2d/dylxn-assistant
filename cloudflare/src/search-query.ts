/** Standardize the explicit bilingual order identifier for retrieval only. */
export function studySearchQuery(question:string) {
  if(!/\border[ _-]ids?\b/iu.test(question))return question
  return question
    .replace(/\border[ _-]ids?\b/giu,'mã đơn')
    .replace(/\bmã đơn (?:trống|rỗng)\b/giu,'mã đơn bị thiếu')
    .replace(/\bbatch\b/giu,'lô')
}
