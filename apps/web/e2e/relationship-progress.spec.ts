import { expect, test } from '@playwright/test'

const updated_at = new Date(Date.now() - 125_000).toISOString()
test('各阶段直接显示动态进度，关闭后停止刷新', async ({ page }) => {
  let reads = 0
  await page.route('**/api/v1/**', route => {
    const path = new URL(route.request().url()).pathname
    if (path === '/api/v1/datasources') return route.fulfill({ json: [{ id:'source', name:'进度测试库', type:'postgresql', status:'healthy', objects:2 }] })
    if (path.endsWith('/onboarding')) return route.fulfill({ json:{ id:'job', status:'profiling', phase:'comparing', progress:65 } })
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
  await page.getByRole('button', { name:'查看进度', exact:true }).click()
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
