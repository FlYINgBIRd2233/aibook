import { apiFetch } from '../../../shared/api/client'

export type Channel = 'all' | '男频' | '女频'
export type Mode = 'formal' | 'trial'
export type DistributionItem = { name: string; work_count: number; share?: number; denominator?: number }
export type GenreResponse = { sample_count: number; category_l1: DistributionItem[]; category_l1_sample_count: number; category_l2: DistributionItem[]; category_l2_sample_count: number; classification_source_note: string }
export type WorkbenchResponse = { sample_count: number; male_sample_count: number; female_sample_count: number; sample_scope: string }
export type RawTagResponse = { sample_count: number; tagged_work_count: number; tag_coverage_denominator: number; items: Array<{ tag: string; work_count: number; coverage_rate: number }>; count_note?: string }
export type StandardOverview = { source: string; mode: Mode; channel: Channel; sample_work_count: number; feature_bearing_work_count: number; feature_relation_count: number; standard_concept_count: number; dimensions: string[]; quality_policy: string }
export type StandardRankingItem = { standard_concept_id: string; standard_concept: string; dimension: string; source_dictionary: string; covered_work_count: number; sample_work_denominator: number; sample_coverage_rate: number | null; mode: Mode }
export type StandardCombination = { standard_concepts: string; dimensions: string; covered_work_count: number; sample_work_denominator: number; sample_coverage_rate: number | null; jaccard_similarity: number | null; conditional_cooccurrence_ratio: number | null }
export type StandardList<T> = { meta: StandardOverview; items: T[] }

function params(values: Record<string, string | number | undefined>) {
  const search = new URLSearchParams()
  Object.entries(values).forEach(([key, value]) => { if (value !== undefined) search.set(key, String(value)) })
  return search.toString()
}

const standardBase = '/api/v1/analysis/standard-features'
export const marketApi = {
  workbench: (channel: Channel, signal?: AbortSignal) => apiFetch<WorkbenchResponse>(`/api/v1/analysis/workbench?${params({ gender: channel === 'all' ? undefined : channel })}`, { signal }),
  genres: (channel: Channel, signal?: AbortSignal) => apiFetch<GenreResponse>(`/api/v1/analysis/genres?${params({ gender: channel === 'all' ? undefined : channel })}`, { signal }),
  rawTags: (channel: Channel, signal?: AbortSignal) => apiFetch<RawTagResponse>(`/api/v1/analysis/tags?${params({ gender: channel === 'all' ? undefined : channel, limit: 12 })}`, { signal }),
  standardOverview: (channel: Channel, mode: Mode, signal?: AbortSignal) => apiFetch<StandardOverview>(`${standardBase}/overview?${params({ channel, mode })}`, { signal }),
  standardRanking: (channel: Channel, mode: Mode, signal?: AbortSignal) => apiFetch<StandardList<StandardRankingItem>>(`${standardBase}/ranking?${params({ channel, mode, limit: 20 })}`, { signal }),
  standardCombinations: (channel: Channel, mode: Mode, signal?: AbortSignal) => apiFetch<StandardList<StandardCombination>>(`${standardBase}/combinations?${params({ channel, mode, size: 2, min_work_count: 3, limit: 30 })}`, { signal }),
  standardDimensions: (channel: Channel, mode: Mode, signal?: AbortSignal) => apiFetch<StandardList<Record<string, unknown>>>(`${standardBase}/dimensions?${params({ channel, mode })}`, { signal }),
}
