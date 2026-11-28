import { request } from './client'

/** 分层样品（岩芯分段）记录，与后端 sediment_section 表字段对应。 */
export type SedimentSection = {
  id: number
  岩芯ID: number
  样品编号: string
  采样站位: string
  分层标签: string
  起始深度: number
  结束深度: number
  分段长度: number
  原深度区间: string
  状态: '待入库' | '已入库' | '移交中' | '已签收'
  pending: boolean
  abnormal: boolean
  登记时间: string | null
  入库时间: string | null
  移交时间: string | null
  签收时间: string | null
  领取人: string | null
  标签历史: { 标签: string; 时间: string; 操作: string; 操作人: string | null }[]
  切点历史: { 起始深度: number; 结束深度: number; 时间: string; 操作: string; 操作人: string | null }[]
}

export type SectionInput = {
  标签: string
  起始深度: number
  结束深度: number
}

export type ActionResult<T = unknown> = {
  ok: boolean
  message: string
  entry?: T
}

export type InventorySummary = {
  ok: boolean
  岩芯ID: number
  样品编号: string
  采样站位: string
  岩芯长度: number
  已交接分段: SedimentSection[]
  已交接总长度: number
  剩余库存分段: SedimentSection[]
  剩余库存总长度: number
  未登记空白长度: number
  库存加总长度: number
  未超原始长度: boolean
  message?: string
}

export type AvailableIntervals = {
  ok: boolean
  岩芯ID: number
  岩芯长度: number
  可登记空白区间: { 起始深度: number; 结束深度: number; 分段长度: number }[]
  可调整分段: SedimentSection[]
  移交中分段: SedimentSection[]
  已签收分段: SedimentSection[]
  message?: string
}

const BASE = '/api/sediment-sections'

async function parseJson<T>(response: Response): Promise<T> {
  return (await response.json()) as T
}

/** 对指定岩芯批量登记分层样品；重送同一份列表后端按内容幂等处理。 */
export async function registerSections(
  coreId: number,
  sections: SectionInput[],
  operator?: string,
): Promise<ActionResult<{ 分段: SedimentSection[]; 数量: number }>> {
  const response = await request(`${BASE}/cores/${coreId}/sections`, {
    method: 'POST',
    body: JSON.stringify({ 岩芯ID: coreId, 分段: sections, 操作人: operator }),
  })
  return parseJson(response)
}

export async function listCoreSections(coreId: number): Promise<{ ok: boolean; items: SedimentSection[]; total: number }> {
  const response = await request(`${BASE}/cores/${coreId}/sections`)
  return parseJson(response)
}

export async function fetchAvailableIntervals(coreId: number): Promise<AvailableIntervals> {
  const response = await request(`${BASE}/cores/${coreId}/available-intervals`)
  return parseJson(response)
}

export async function fetchCoreInventory(coreId: number): Promise<InventorySummary> {
  const response = await request(`${BASE}/cores/${coreId}/inventory`)
  return parseJson(response)
}

export async function fetchSectionTrace(sectionId: number): Promise<Record<string, any>> {
  const response = await request(`${BASE}/sections/${sectionId}`)
  return parseJson(response)
}

export async function runSectionAction(
  sectionId: number,
  action: '执行入库' | '移交样品' | '签收取样',
  operator?: string,
): Promise<ActionResult<SedimentSection>> {
  const response = await request(`${BASE}/sections/${sectionId}/actions`, {
    method: 'POST',
    body: JSON.stringify({ action, 操作人: operator }),
  })
  return parseJson(response)
}

export async function relabelSection(
  sectionId: number,
  newLabel: string,
  operator?: string,
): Promise<ActionResult<SedimentSection>> {
  const response = await request(`${BASE}/sections/${sectionId}/relabel`, {
    method: 'POST',
    body: JSON.stringify({ 新标签: newLabel, 操作人: operator }),
  })
  return parseJson(response)
}

export async function adjustSectionInterval(
  sectionId: number,
  start: number,
  end: number,
  operator?: string,
): Promise<ActionResult<SedimentSection>> {
  const response = await request(`${BASE}/sections/${sectionId}/interval`, {
    method: 'POST',
    body: JSON.stringify({ 起始深度: start, 结束深度: end, 操作人: operator }),
  })
  return parseJson(response)
}
