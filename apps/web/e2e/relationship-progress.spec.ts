import { expect, test, type Page } from '@playwright/test'

const updated_at = new Date(Date.now() - 125_000).toISOString()
test('各阶段直接显示动态进度，关闭后停止刷新', async ({ page }) => {
  let reads = 0
  await page.route('**/api/v1/**', route => {
    const path = new URL(route.request().url()).pathname
    if (path.endsWith('/tables')) return route.fulfill({json:{items:[],total:0}})
    if (path === '/api/v1/datasources') return route.fulfill({ json: [{ id:'source', name:'进度测试库', type:'postgresql', status:'healthy', objects:2 }] })
    if (path.endsWith('/onboarding')) return route.fulfill({ json:{ id:'job', status:'profiling', phase:'comparing', progress:65, details:{stage_done:82,stage_total:144} } })
    if (path.endsWith('/onboarding/job/progress')) {
      reads++
      const completed = reads === 1 ? 82 : 83
      return route.fulfill({ json:{
        status:'profiling', progress:65, phase:'comparing', updated_at,
        stages:[
          { id:'organizing_recall_groups', status:'completed', total:2, done:2, tasks:[] },
          { id:'comparing', status:'running', total:144, tasks:[
            ...Array.from({length:completed + 5}, (_, index) => ({
              id:`batch-${index}`, kind:'progress_batch', status:index < completed ? 'completed' : 'running',
            })),
            { id:'request', kind:'compare', status:'running', activity:'model_response' },
          ] },
        ],
      } })
    }
    return route.fulfill({ json:[] })
  })
  await page.goto('/datasources')
  const card = page.locator('.source-card').filter({hasText:'进度测试库'})
  await expect(card).toBeVisible()
  await expect(card).not.toContainText('65%')
  await expect(card.locator('.t-progress')).toHaveCount(0)
  await card.locator('.source-item').click()
  await page.getByRole('button',{name:'关联关系',exact:true}).click()
  const task = page.locator('.task-state')
  await expect(task).toContainText('已处理 82 / 144 批')
  await expect(task).not.toContainText('65%')
  await task.getByRole('button', { name:'查看进度', exact:true }).click()
  const drawer = page.locator('.progress-drawer')
  await expect(drawer).not.toContainText(/\d+%/)
  await expect(drawer.locator('.t-progress, [role="progressbar"]')).toHaveCount(0)
  await expect(drawer).toContainText('等待模型响应')
  const activity = drawer.locator('.analysis-activity')
  await expect(activity).toBeVisible()
  expect(await activity.evaluate(el => el.clientWidth === el.parentElement!.clientWidth)).toBe(true)
  const motion = () => activity.evaluate(el => getComputedStyle(el, '::after').animationName)
  await expect.poll(motion).not.toBe('none')
  await page.emulateMedia({ reducedMotion:'reduce' })
  await expect.poll(motion).toBe('none')
  const stage = page.getByRole('region',{name:'分组关联分析',exact:true})
  await expect(stage.getByText('完成 82 / 144',{exact:true})).toBeVisible()
  await expect(stage.getByText('运行中 5',{exact:true})).toBeVisible()
  await expect(stage.getByText('排队中 57',{exact:true})).toBeVisible()
  await expect(stage.getByText('失败 0',{exact:true})).toBeVisible()
  const titlePosition = await stage.getByText('分组关联分析',{exact:true}).boundingBox()
  const countPosition = await stage.getByText('完成 82 / 144',{exact:true}).boundingBox()
  expect(countPosition!.x - titlePosition!.x).toBeLessThan(220)
  const organization = page.getByRole('region',{name:'整理召回组',exact:true})
  await expect(organization).toContainText('完成 2 / 2')
  await expect(organization.getByText('已完成',{exact:true})).toBeVisible()
  await expect(page.getByText(/无新进展/)).toBeVisible()
  await expect(stage.getByRole('button')).toHaveCount(0)
  await expect(stage.getByRole('table')).toHaveCount(0)
  await expect(stage.getByText('完成 83 / 144',{exact:true})).toBeVisible()
  await expect(stage.getByText('排队中 56',{exact:true})).toBeVisible()
  const readsBeforeClose = reads
  await page.locator('.t-drawer__footer').getByRole('button', {name:'关闭'}).click()
  await expect(stage).toBeHidden()
  await page.waitForTimeout(4300)
  expect(reads).toBe(readsBeforeClose)
})

async function openFinishedProgress(page: Page, progress: {status:string;stages:unknown[];[key:string]:unknown}) {
  await page.route('**/api/v1/**', route => {
    const path = new URL(route.request().url()).pathname
    if (path.endsWith('/tables')) return route.fulfill({json:{items:[],total:0}})
    if (path === '/api/v1/datasources') return route.fulfill({json:[
      {id:'db',name:'已分析的库',type:'mysql',status:'healthy',objects:8},
    ]})
    if (path.endsWith('/onboarding')) return route.fulfill({json:{
      id:'job',status:progress.status,phase:'complete',progress:100,
    }})
    if (path.endsWith('/onboarding/job/progress')) return route.fulfill({json:progress})
    return route.fulfill({json:[]})
  })
  await page.goto('/datasources')
  await page.getByText('已分析的库',{exact:true}).click()
  await page.getByRole('button',{name:'关联关系',exact:true}).click()
  await page.getByRole('button',{name:'查看进度',exact:true}).click()
}

test('分析结束后可以回看最后一次进度', async ({ page }) => {
  await openFinishedProgress(page, {
    status:'completed', progress:100, phase:'publishing', updated_at,
    stages:[
      {id:'retrieving_keywords', status:'completed', done:2, total:2, tasks:[
        {kind:'retrieval', status:'completed'}, {kind:'retrieval', status:'completed'},
        {kind:'retrieval', status:'completed'},
      ]},
      {id:'publishing',status:'completed',tasks:[]},
    ],
  })
  await expect(page.getByRole('region',{name:'发布关系',exact:true})).toContainText('已完成')
  const drawer = page.locator('.progress-drawer')
  await expect(drawer.getByRole('status')).toHaveText('已完成')
  await expect(drawer.getByRole('region',{name:'召回相关表'})).toContainText('完成 2 / 2')
  await expect(drawer).not.toContainText(/\d+%/)
  await expect(drawer.locator('.t-progress, .analysis-activity')).toHaveCount(0)
  await expect(page.getByRole('region',{name:'整理召回组',exact:true})).toContainText('已完成')
  await expect(page.getByRole('region',{name:'读取已保存表结构',exact:true})).toContainText('已完成')
})

test('部分完成显示失败阶段和数量', async ({ page }) => {
  await openFinishedProgress(page, {
    status:'completed_with_pending', progress:100, phase:'publishing', updated_at,
    failure_counts:{processing_proposals:1, analyzing_large_groups:2, organizing_recall_groups:1},
    stages:[
      {id:'processing_proposals',status:'partial',failed:1,tasks:[]},
      {id:'analyzing_large_groups',status:'partial',failed:2,tasks:[]},
    ],
  })
  await expect(page.getByRole('region',{name:'处理单条关系提议',exact:true})).toContainText('失败 1')
  await expect(page.getByRole('region',{name:'分析大分组',exact:true})).toContainText('失败 2')
  await expect(page.getByRole('region',{name:'整理召回组',exact:true})).toContainText('有失败项')
})

test('从卡片直接查看进度，只有下游有进度时才将省略的步骤显示为已完成', async ({ page }) => {
  let phase = 'retrieving_keywords'
  let status = 'profiling'
  await page.route('**/api/v1/**', route => {
    const path = new URL(route.request().url()).pathname
    if (path === '/api/v1/datasources') return route.fulfill({json:[
      {id:'other',name:'其他库',type:'mysql',status:'healthy',objects:2},
      {id:'source',name:'小表集',type:'postgresql',status:'healthy',objects:3},
    ]})
    if (path.endsWith('/other/onboarding')) return route.fulfill({json:{id:'other-job',status:'profiling',phase:'comparing'}})
    if (path.endsWith('/source/onboarding')) return route.fulfill({json:{id:'job',status,phase}})
    if (path.endsWith('/source/onboarding/job/progress')) return route.fulfill({json:{
      status, phase:phase || null, updated_at,
      stages:phase ? [{id:phase,status:status==='cancelled'?'cancelled':'running',tasks:[]}] : [],
    }})
    return route.fulfill({json:[]})
  })
  await page.goto('/datasources')
  const card = page.locator('.source-card').filter({hasText:'小表集'})
  await card.getByRole('button',{name:'查看进度',exact:true}).click()
  await expect(page.locator('.progress-drawer')).toBeVisible()
  await expect(page.locator('.source-form-panel')).toHaveCount(0)
  await expect(card).toBeVisible()
  const group = page.getByRole('region',{name:'整理召回组',exact:true})
  const refresh = page.locator('.t-drawer__footer').getByRole('button',{name:'刷新',exact:true})
  await expect(group).toContainText('待开始')
  phase = 'comparing'
  await refresh.click()
  await expect(group).toContainText('已完成')
  await expect(group.locator('.stage-counts')).toHaveCount(0)
  await expect(page.getByRole('region',{name:'验证关系依据',exact:true})).toContainText('待开始')
  status = 'cancelled'
  await refresh.click()
  await expect(page.getByRole('region',{name:'分组关联分析',exact:true})).toContainText('已取消')
  await expect(page.getByRole('region',{name:'发布关系',exact:true})).toContainText('未执行')
  await expect(page.locator('.progress-drawer .analysis-activity')).toHaveCount(0)
  phase = ''
  await refresh.click()
  await expect(page.getByText('这次任务没有可查看的阶段记录。')).toBeVisible()
  await expect(group).toHaveCount(0)
  await page.locator('.t-drawer__footer').getByRole('button',{name:'关闭'}).click()
  await expect(page.locator('.progress-drawer')).toBeHidden()
  await expect(card).toBeVisible()
  await expect(page.locator('.source-form-panel')).toHaveCount(0)
})

test('核验以候选条数展示实际进展，不把已调度的批次当成全部工作', async ({page}) => {
  let done = 0
  await page.route('**/api/v1/**', route => {
    const path = new URL(route.request().url()).pathname
    if (path.endsWith('/tables')) return route.fulfill({json:{items:[],total:0}})
    if (path.endsWith('/datasources')) return route.fulfill({json:[{id:'a',name:'进度库',type:'mysql',status:'healthy',objects:5}]})
    const job = {id:'j',status:'profiling',phase:'researching',progress:74}
    if (path.endsWith('/onboarding')) return route.fulfill({json:{...job,details:{stage_done:done,stage_total:480}}})
    if (path.endsWith('/onboarding/j/progress')) return route.fulfill({json:{...job,stages:[
      {id:'researching',status:'running',done,total:480,tasks:[
        {kind:'progress_batch',status:'running',activity:'model_slot'},
        {kind:'progress_batch',status:'running',activity:'datasource_evidence'},
        ...(done ? [{kind:'progress_batch',status:'completed'}] : []),
      ]},
    ]}})
    return route.fulfill({json:[]})
  })
  await page.goto('/datasources')
  await page.getByText('进度库',{exact:true}).click()
  await page.getByRole('button',{name:'关联关系',exact:true}).click()
  await expect(page.locator('.task-state')).toContainText('已处理 0 / 480 条候选关系')
  await page.getByRole('button',{name:'查看进度',exact:true}).click()
  const stage = page.getByRole('region',{name:'验证关系依据',exact:true})
  await expect(stage).toContainText('已处理 0 / 480 条候选关系')
  await expect(stage).toContainText('排队中 1 批')
  await expect(page.locator('.progress-drawer .summary')).toContainText('读取数据样本')
  done = 16
  await page.locator('.t-drawer__footer').getByRole('button',{name:'刷新',exact:true}).click()
  await expect(stage).toContainText('已处理 16 / 480 条候选关系')
  await expect(stage).toContainText('完成 1 批')
  await expect(stage).not.toContainText('完成 1 / 3')
  await expect(page.locator('.task-state')).toContainText('已处理 16 / 480 条候选关系')
})
