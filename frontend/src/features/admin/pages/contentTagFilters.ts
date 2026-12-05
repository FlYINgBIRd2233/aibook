export type ContentTagSource = 'all' | 'author' | 'platform' | 'new'
export type ContentTagGender = 'male' | 'female'

const sourceValues: ContentTagSource[] = ['all', 'author', 'platform', 'new']

export function resolveContentTagFilters(sourceParam: string | null, genderParam: string | null) {
  const source: ContentTagSource = sourceParam === 'standard' ? 'new'
    : sourceParam && sourceValues.includes(sourceParam as ContentTagSource) ? sourceParam as ContentTagSource
      : 'all'
  const gender: ContentTagGender = genderParam === 'female' ? 'female' : 'male'
  return { source, gender }
}
