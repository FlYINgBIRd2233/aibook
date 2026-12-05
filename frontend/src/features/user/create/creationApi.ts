import { apiFetch } from '../../../shared/api/client'
import type { WritingChannel, WritingStrategy } from '../../../stores/writingDraftStore'

export const strategies: Array<{ id: WritingStrategy; label: string }> = [
  { id: 'heat', label: '热度优先' }, { id: 'robust', label: '稳健优先' },
  { id: 'innovation', label: '创新优先' }, { id: 'explore', label: '新趋势探索' },
]
export type { WritingChannel, WritingStrategy } from '../../../stores/writingDraftStore'
export const dimensions = ['主角人设', '人物关系', '核心设定', '剧情模式', '核心冲突', '情绪卖点']
export type CategoryItem = { channel: WritingChannel; genre: string; unified_subcategory_id: string; display_name: string; mapping_version: string; enabled_for_creation: boolean; mapping_status: string }
export type CategoriesResponse = { channel: WritingChannel; mapping_version: string; genres: string[]; items: CategoryItem[]; unmapped_source_categories: Array<{ genre: string; platform: string; original_category: string; sample_size: number; mapping_status: 'unmapped' }> }
export type OptionTag = { tag_id: string; name: string; platform: string; work_count: number; support_count?: number; strategy?: WritingStrategy; recommendation_source?: string }
export type OptionFeature = { feature_id: string; feature_namespace: 'legacy' | 'standard'; feature_name: string; dimension: string; tier1_name?: string | null; tier2_id?: string | null; tier2_name?: string | null; recommendation_reason?: string; evidence_level?: string; period_count?: number; source_dictionary?: string | null; authorization_source?: string; support_count?: number; work_count?: number; strategy?: WritingStrategy }
export type SourceCategory = { platform: string; original_category: string }
export type CreationContext = { channel: WritingChannel; genre: string; original_category: string; original_category_platform: string; unified_subcategory_id: string; display_name: string; mapping_version: string; source_categories: SourceCategory[]; strategy: WritingStrategy; target_length: number; selected_dimensions?: string[]; dimension?: string; test_mode?: boolean }
export type FinalSelection = { platform_original_tags: Array<{ platform: string; tag: string }>; selected_features: Array<{ feature_namespace: 'legacy' | 'standard'; feature_id: string; name?: string; dimension?: string; tier1_name?: string | null; tier2_id?: string | null; tier2_name?: string | null; source_dictionary?: string | null; authorization_source?: string }>; selected_dimensions?: string[] }
export type RecommendationSnapshot = Record<string, unknown>
export type StrategyRecommendations = { status: 'available' | 'insufficient_data'; message: string; rank_categories: string[]; ranked_unique_work_count: number; source_rank_work_counts: Record<string, number>; tag_recommendations: OptionTag[]; feature_recommendations: OptionFeature[] }
export type OptionsResponse = { channel: WritingChannel; genre_options: string[]; unified_subcategory_id: string; display_name: string; mapping_version: string; source_categories: SourceCategory[]; sample_size: number; original_tags: OptionTag[]; strategy_recommendations: StrategyRecommendations; recommendation_snapshot: RecommendationSnapshot; features: OptionFeature[]; dimensions: string[] }
export type BriefRequest = { creation_context: CreationContext; recommendation_snapshot: RecommendationSnapshot | null; final_selection: FinalSelection; user_prompt: string }
export type BriefFieldError = { field: string; code: string; message: string }
export type BriefResponse = { creation_context: CreationContext; recommendation_snapshot: RecommendationSnapshot | null; final_selection: FinalSelection; user_prompt: string; structured_brief: Record<string, unknown>; validation: { authorized: boolean; sample_size: number } }
export type GenerateRequest = { creation_context: CreationContext; recommendation_snapshot?: RecommendationSnapshot | null; final_selection: FinalSelection; user_prompt: string; writing_styles?: string[] }
export type GenerationQualityChecks = { strategy_present: boolean; length: { actual_non_whitespace: number; target: number; within_target_band: boolean }; feature_literal_checks: Array<{ feature: string; found: boolean }>; feature_literal_coverage: number | null; same_tier2_multi_selection: string[]; possible_mechanical_stacking: boolean; reference_overlap: { method: string; max_overlap: number; reference_count: number; flagged_for_manual_review: boolean; scope_note: string }; manual_reading_recommended: boolean; limitations: string[] }
export type GenerateResponse = { status: 'complete'; action: 'generate_prose'; result: { text: string; model: string; usage: unknown; elapsed_ms: number | null; character_count: number; target_length: number; length_status: string; quality_checks?: GenerationQualityChecks }; configuration: Record<string, unknown>; source: string }
export type SavedWork = { work_id: number; title: string; body: string; configuration: Record<string, unknown>; model_name: string; channel?: string; genre?: string; original_category?: string; strategy?: string; created_at?: string; updated_at?: string; character_count?: number; target_length?: number; generation_metadata?: { generated_at?: string; [key: string]: unknown } }
export type SavedWorkListItem = SavedWork & { channel?: string; genre?: string; strategy?: string; created_at?: string; updated_at?: string; character_count?: number; target_length?: number; generation_metadata?: { generated_at?: string } }

export const creationApi = {
  categories: (channel: WritingChannel, genre?: string, signal?: AbortSignal) => apiFetch<CategoriesResponse>(`/api/v1/writing/categories?channel=${channel}${genre ? `&genre=${encodeURIComponent(genre)}` : ''}`, { signal }),
  options: (body: { channel: WritingChannel; genre: string; unified_subcategory_id: string; mapping_version: string; strategy: WritingStrategy; test_mode: false }, signal?: AbortSignal) => apiFetch<OptionsResponse>('/api/v1/writing/options', { method: 'POST', body: JSON.stringify(body), signal, timeoutMs: 60_000 }),
  brief: (body: BriefRequest, signal?: AbortSignal) => apiFetch<BriefResponse>('/api/v1/recommendations/brief', { method: 'POST', body: JSON.stringify(body), signal, timeoutMs: 60_000 }),
  generate: (body: GenerateRequest, signal?: AbortSignal) => apiFetch<GenerateResponse>('/api/v1/writing/generate', { method: 'POST', body: JSON.stringify(body), signal, timeoutMs: 180_000 }),
  save: (body: { title: string; body: string; channel: WritingChannel; genre: string; original_category?: string; strategy: WritingStrategy; configuration: Record<string, unknown>; model_name: string }) => apiFetch<SavedWork>('/api/v1/writing/works', { method: 'POST', body: JSON.stringify(body), timeoutMs: 60_000 }),
  read: (id: number, signal?: AbortSignal) => apiFetch<SavedWork>(`/api/v1/writing/works/${id}`, { signal }),
  list: (signal?: AbortSignal) => apiFetch<{ items: SavedWorkListItem[] }>('/api/v1/writing/works', { signal }),
  update: (id: number, body: { title: string; body: string }) => apiFetch<SavedWork>(`/api/v1/writing/works/${id}`, { method: 'PATCH', body: JSON.stringify(body), timeoutMs: 60_000 }),
  remove: (id: number) => apiFetch<{ deleted: boolean; work_id: number }>(`/api/v1/writing/works/${id}`, { method: 'DELETE', timeoutMs: 60_000 }),
  continueGenerate: (configuration: Record<string, unknown>, sourceText: string, userRequirements: string, signal?: AbortSignal) => {
    const continuationConfiguration = { ...configuration }
    delete continuationConfiguration.user_prompt
    delete continuationConfiguration.user_requirements
    // Saved records retain both the frozen selection and legacy top-level aliases.
    // The Generate endpoint revalidates the frozen selection against current scope.
    delete continuationConfiguration.original_tag_sources
    delete continuationConfiguration.features
    delete continuationConfiguration.selected_dimensions
    const user_requirements = `请基于以下已保存原文继续创作，保持人物和事件状态衔接，不要重写原文。\n\n已保存原文上下文：\n${sourceText}\n\n本次续写要求：\n${userRequirements}`
    return apiFetch<GenerateResponse>('/api/v1/writing/generate', { method: 'POST', body: JSON.stringify({ configuration: continuationConfiguration, user_requirements }), signal, timeoutMs: 180_000 })
  },
}
