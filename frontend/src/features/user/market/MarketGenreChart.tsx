import * as echarts from 'echarts/core'
import { use } from 'echarts/core'
import { PieChart } from 'echarts/charts'
import { LegendComponent, TooltipComponent } from 'echarts/components'
import { CanvasRenderer } from 'echarts/renderers'
import ReactECharts from 'echarts-for-react/esm/core'

use([PieChart, LegendComponent, TooltipComponent, CanvasRenderer])
import type { Channel } from './marketApi'

type Genre = { name: string; work_count: number; share?: number }
type Props = { male: Genre[]; female: Genre[]; selected: Channel }
const palette = ['#7666e8', '#ea91ad', '#63b7a4', '#efb45d', '#5e9cdd', '#9a7ad9', '#e87970', '#84bd72']
const formatCount = (value: number) => new Intl.NumberFormat('zh-CN').format(value)

export function MarketGenreChart({ male, female, selected }: Props) {
  const data = selected === '男频' ? male : selected === '女频' ? female : [...male, ...female]
  const chartData = selected === 'all' ? [...male.map(item => ({ ...item, name: `男频 · ${item.name}` })), ...female.map(item => ({ ...item, name: `女频 · ${item.name}` }))] : data
  const option = {
    color: palette,
    tooltip: { trigger: 'item', textStyle: { fontSize: 15, lineHeight: 22 }, formatter: (item: { name: string; value: number; percent: number }) => `${item.name}<br/>覆盖作品 ${formatCount(item.value)} 部<br/>占已确认分类样本 ${item.percent}%` },
    legend: { bottom: 0, type: 'scroll', textStyle: { color: '#77758b', fontSize: 14 } },
    series: [{ name: '已确认题材', type: 'pie', radius: ['43%', '70%'], center: ['50%', '47%'], avoidLabelOverlap: true,
      itemStyle: { borderColor: '#fff', borderWidth: 3, borderRadius: 5 }, label: { show: false },
      emphasis: { scale: true, label: { show: true, fontSize: 16, fontWeight: 700, formatter: '{b}\n{c}部' } },
      data: chartData.slice(0, 14).map((item, index) => ({ name: item.name, value: item.work_count, itemStyle: { color: palette[index % palette.length] } })),
    }],
  }
  const total = data.reduce((sum, item) => sum + item.work_count, 0)
  return <div className="genre-chart-wrap"><div className="chart-caption"><span><i style={{ background: palette[0] }} />{selected === 'all' ? '当前频道' : selected}<b>{formatCount(total)}</b>部已确认分类作品</span></div><ReactECharts echarts={echarts} option={option} style={{ height: 310 }} notMerge lazyUpdate /></div>
}
