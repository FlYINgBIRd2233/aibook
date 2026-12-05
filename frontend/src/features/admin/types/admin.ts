export type AdminRow = Record<string, unknown> & { key?: string | number }
export type AdminPageData = { items?: AdminRow[]; total?: number; page?: number; page_count?: number }
export type MappingGroup = {
  unified_subcategory_id: string
  genre: string
  display_name: string
  channel: 'male' | 'female'
  mapping_status: string
  source_categories: Array<{ platform: string; original_category: string }>
}
export type MappingData = { mapping_version: string; channels: Record<string, { enabled_for_creation: boolean; groups: MappingGroup[] }> }
