import http from './http'

/** 地区分析页（围绕购入热点地图）：一次请求返回整页数据 */
export const regionAnalysisApi = {
  summary: (params) => http.get('/use_web/region-analysis/summary', { params }),
}
