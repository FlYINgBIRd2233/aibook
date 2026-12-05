import { create } from 'zustand'
import { createJSONStorage, persist } from 'zustand/middleware'
import type { BriefResponse, FinalSelection, GenerationQualityChecks, OptionsResponse } from '../features/user/create/creationApi'

export type WritingChannel = 'male' | 'female'
export type WritingStrategy = 'heat' | 'robust' | 'innovation' | 'explore'
export type WritingStyle = '\u723d\u611f\u53cd\u51fb\u578b' | '\u60ac\u5ff5\u53cd\u8f6c\u578b' | '\u7ec6\u817b\u60c5\u611f\u578b' | '\u8f7b\u677e\u5e7d\u9ed8\u578b' | '\u9ad8\u80fd\u5feb\u8282\u594f\u578b' | '\u60ac\u7591\u538b\u8feb\u578b' | '\u6e29\u6696\u6cbb\u6108\u578b' | '\u73b0\u5b9e\u624e\u5fc3\u578b' | '\u7b2c\u4e00\u4eba\u79f0\u503e\u8bc9\u578b' | '\u5bf9\u8bdd\u63a8\u52a8\u578b' | '\u9ed1\u8272\u5e7d\u9ed8\u578b' | '\u7535\u5f71\u753b\u9762\u611f'
export type WritingDraft = {
  channel?: WritingChannel
  genre: string
  unifiedSubcategoryId: string
  mappingVersion: string
  strategy: WritingStrategy | null
  requirements: string
  writingStyles: WritingStyle[]
  targetLength: number
  recommendation: OptionsResponse | null
  finalSelection: FinalSelection | null
  frozenBrief: BriefResponse | null
  generated: { text: string; model: string; configuration: Record<string, unknown>; quality_checks?: GenerationQualityChecks } | null
  savedWorkId: number | null
  step: 'direction' | 'materials' | 'brief' | 'generated'
}
const initialDraft: WritingDraft = { genre: '', unifiedSubcategoryId: '', mappingVersion: '', strategy: null, requirements: '', writingStyles: [], targetLength: 1500, recommendation: null, finalSelection: null, frozenBrief: null, generated: null, savedWorkId: null, step: 'direction' }
type DraftStore = {
  draft: WritingDraft
  updateInputs: (patch: Partial<Pick<WritingDraft, 'channel' | 'genre' | 'unifiedSubcategoryId' | 'mappingVersion' | 'strategy' | 'requirements' | 'targetLength'>>) => void
  setRecommendation: (value: OptionsResponse) => void
  setFinalSelection: (value: FinalSelection) => void
  setBrief: (value: BriefResponse) => void
  setGenerated: (value: NonNullable<WritingDraft['generated']>) => void
  setWritingStyles: (value: WritingStyle[]) => void
  markGeneratedSaved: (workId: number) => void
  resetDraft: () => void
}
export const useWritingDraftStore = create<DraftStore>()(persist((set) => ({
  draft: initialDraft,
  updateInputs: (patch) => set((state) => {
    const scopeChanged = ['channel', 'genre', 'unifiedSubcategoryId', 'mappingVersion', 'strategy'].some((key) => key in patch && patch[key as keyof typeof patch] !== state.draft[key as keyof WritingDraft])
    return { draft: { ...state.draft, ...patch, ...(scopeChanged ? { recommendation: null, finalSelection: null, frozenBrief: null, generated: null, step: 'direction' as const } : { frozenBrief: null, generated: null }), savedWorkId: null } }
  }),
  setRecommendation: (recommendation) => set((state) => {
    const recommendedTags = recommendation.strategy_recommendations.tag_recommendations.slice(0, 5).map(({ platform, name }) => ({ platform, tag: name }))
    const recommendedFeatures = recommendation.strategy_recommendations.feature_recommendations.slice(0, 6).map((feature) => ({ feature_namespace: feature.feature_namespace, feature_id: feature.feature_id, name: feature.feature_name, dimension: feature.dimension, tier1_name: feature.tier1_name, tier2_id: feature.tier2_id, tier2_name: feature.tier2_name, source_dictionary: feature.source_dictionary, authorization_source: feature.authorization_source }))
    return { draft: { ...state.draft, recommendation, finalSelection: { platform_original_tags: recommendedTags, selected_features: recommendedFeatures, selected_dimensions: [...new Set(recommendedFeatures.map((x) => x.dimension).filter((x): x is string => Boolean(x)))] }, frozenBrief: null, generated: null, savedWorkId: null, step: 'materials' } }
  }),
  setFinalSelection: (finalSelection) => set((state) => ({ draft: { ...state.draft, finalSelection, frozenBrief: null, generated: null, savedWorkId: null, step: 'materials' } })),
  setBrief: (frozenBrief) => set((state) => ({ draft: { ...state.draft, frozenBrief, generated: null, savedWorkId: null, step: 'brief' } })),
  setGenerated: (generated) => set((state) => ({ draft: { ...state.draft, generated, savedWorkId: null, step: 'generated' } })),
  setWritingStyles: (writingStyles) => set((state) => ({ draft: { ...state.draft, writingStyles, generated: null, savedWorkId: null } })),
  markGeneratedSaved: (savedWorkId) => set((state) => ({ draft: { ...state.draft, savedWorkId } })),
  resetDraft: () => set({ draft: initialDraft }),
}), { name: 'novelscope.writing-draft', version: 4, storage: createJSONStorage(() => sessionStorage), partialize: (state) => ({ draft: state.draft }) as DraftStore,
  migrate: (persisted) => {
    const state = persisted as { draft?: Partial<WritingDraft> } | undefined
    return { draft: { ...initialDraft, ...state?.draft, writingStyles: Array.isArray(state?.draft?.writingStyles) ? state.draft.writingStyles : [], strategy: null, recommendation: null, finalSelection: null, frozenBrief: null, generated: null, step: 'direction' } } as DraftStore
  },
}))
