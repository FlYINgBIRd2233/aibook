import { useQuery } from '@tanstack/react-query'
import { marketApi, type Channel, type Mode } from './marketApi'

export function useMarketData(channel: Channel, mode: Mode) {
  const queryKey = ['market-analysis', channel, mode] as const
  const workbench = useQuery({ queryKey: [...queryKey, 'workbench'], queryFn: ({ signal }) => marketApi.workbench(channel, signal) })
  const genres = useQuery({ queryKey: [...queryKey, 'genres'], queryFn: ({ signal }) => marketApi.genres(channel, signal) })
  const tags = useQuery({ queryKey: [...queryKey, 'raw-tags'], queryFn: ({ signal }) => marketApi.rawTags(channel, signal) })
  const standard = useQuery({ queryKey: [...queryKey, 'standard-overview'], queryFn: ({ signal }) => marketApi.standardOverview(channel, mode, signal) })
  const ranking = useQuery({ queryKey: [...queryKey, 'standard-ranking'], queryFn: ({ signal }) => marketApi.standardRanking(channel, mode, signal) })
  const combinations = useQuery({ queryKey: [...queryKey, 'standard-combinations'], queryFn: ({ signal }) => marketApi.standardCombinations(channel, mode, signal) })
  const dimensions = useQuery({ queryKey: [...queryKey, 'standard-dimensions'], queryFn: ({ signal }) => marketApi.standardDimensions(channel, mode, signal) })
  const queries = [workbench, genres, tags, standard, ranking, combinations, dimensions]
  return { workbench, genres, tags, standard, ranking, combinations, dimensions, isLoading: queries.some(query => query.isLoading), errors: queries.filter(query => query.isError), refetchAll: () => Promise.all(queries.map(query => query.refetch())) }
}
