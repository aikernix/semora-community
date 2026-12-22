// Keep progress text consistent across the directory, task details and progress drawer.
export const phaseLabels: Record<string,string> = {
  queued:'等待调度', testing:'验证连接', probing:'探测数据库能力', scanning:'扫描表结构',
  using_persisted_metadata:'读取已保存表结构', discovering:'准备表结构', preparing:'准备表结构',
  profiling:'准备分析资料', understanding_tables:'理解表与字段职责', document_analysis:'解析资料文件',
  reading:'提取搜索线索', keyword_inputs:'准备关键词资料',
  extracting_keywords:'提取关键词', extracting_cross_keywords:'补充跨源关键词',
  retrieving_keywords:'召回相关表', retrieval:'关键词检索', cross_retrieval:'跨源关键词检索',
  organizing_recall_groups:'整理召回组', expanding:'扩展关键词', keyword_expansion:'补查关键词',
  comparison_inputs:'准备分组资料', comparing:'分组关联分析', comparing_cross_source:'跨源分组关联分析',
  analyzing_large_groups:'分析大分组', checking_references:'核查引用完整性',
  processing_proposals:'处理单条关系提议', researching:'验证关系依据',
  auditing_evidence:'复核新增证据', auditing_domains:'核查编号体系', building:'生成本体', publishing:'发布关系',
  resuming:'恢复任务', keywords_complete:'关键词提取完成', organization_complete:'召回组整理完成',
  retrieval_complete:'关键词检索完成', discovery_complete:'关系发现完成', interrupted:'阶段任务已中断',
  cancelling:'正在取消', cancelled:'已取消', failed:'处理失败', incomplete:'部分分析未完成，原生效关系保留',
  complete:'关联关系已更新', complete_with_pending:'关联分析已完成，有待审核',
}

export function phaseLabel(phase?: string, cross = false) {
  if (cross && phase === 'discovering') return '准备跨源表结构'
  return phase ? phaseLabels[phase] || '处理中' : '尚未开始'
}

// Only the server knows total work. A batch may contain many candidate relationships.
export const candidatePhases = new Set(['processing_proposals','researching','auditing_evidence','auditing_domains'])
const units: Record<string,string> = {
  extracting_keywords:'批', extracting_cross_keywords:'批', comparing:'批', comparing_cross_source:'批',
  organizing_recall_groups:'组', analyzing_large_groups:'组',
  retrieving_keywords:'个关键词', cross_retrieval:'个关键词',
}

export function stageProgress(phase?: string, done?: number, total?: number) {
  const unit = phase && (candidatePhases.has(phase) ? '条候选关系' : units[phase])
  if (!unit || done == null || total == null || !Number.isInteger(done) || !Number.isInteger(total)
      || total <= 0 || done < 0 || done > total) return ''
  return `已处理 ${done} / ${total} ${unit}`
}
