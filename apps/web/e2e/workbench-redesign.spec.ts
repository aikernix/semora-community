import { expect, test, type Page } from '@playwright/test'

const domains = [
  { domain: 'one', name: '业务域甲', sourceMode: 'online', objects: 7 },
  { domain: 'two', name: '业务域乙', sourceMode: 'online' },
]
const sql = "SELECT month, count(*) FROM orders WHERE source = %(p0)s GROUP BY month ORDER BY month DESC"
const rows = [['2026-03', 3], ['2026-02', 2], ['2026-01', 1]]
const result = { columns: ['month', 'cnt'], rows, row_count: 3, truncated: false }
async function open(page: Page) {
  const countRequests: string[] = []
  const writes: Array<{ path: string; body: unknown }> = []
  let session: Record<string, unknown> | undefined
  const run = {
    id: 'r', session_id: 's', question: '每月总数', domain: 'one', status: 'completed', events: [], evidence: [],
    result, plan: { sql_program: { steps: [{ name: 'count', output_labels: { month: '月份', cnt: '数量' } }] } },
    sql: { physical_sql: sql, dialect: 'postgres', parameters: { p0: 'A' } },
  }
  await page.route('**/api/v1/**', route => {
    const request = route.request()
    const path = new URL(request.url()).pathname.slice('/api/v1'.length)
    if (request.method() !== 'GET') {
      const body = request.postDataJSON()
      writes.push({ path, body })
      if (path === '/sessions') {
        session = { ...body, id: 's', run_count: 0, created_at: '2026-10-20T10:00:00Z' }
        return route.fulfill({ json: session })
      }
      if (path === '/sessions/s/messages') {
        session = { ...session, run_count: 1, latest_status: 'completed' }
        return route.fulfill({ json: run })
      }
      return route.fulfill({ status: 400 })
    }
    if (path === '/domains') return route.fulfill({ json: domains })
    if (path === '/model/status') return route.fulfill({ json: { configured: true } })
    if (path === '/sessions') return route.fulfill({ json: session ? [session] : [] })
    if (path === '/sessions/s/runs') return route.fulfill({ json: [run] })
    if (path.endsWith('/knowledge-count')) countRequests.push(path)
    return route.fulfill({ json: [] })
  })
  await page.goto('/workbench')
  await expect(page.locator('.query-composer .scope')).toHaveText('业务域甲')
  await expect(page.locator('.session-empty')).toContainText('当前业务域暂无可见记录')
  expect(countRequests).toEqual([])
  return writes
}

test('drafts survive navigation, stay domain-local, and examples do not submit a query', async ({ page }) => {
  const writes = await open(page)
  const objective = page.getByRole('textbox', { name: '查询需求' })
  const title = page.getByRole('textbox', { name: '查询名称', exact: true })
  const placeholder = await title.getAttribute('placeholder')
  await page.locator('.examples button').first().click()
  await expect(objective).not.toHaveValue('')
  await expect(title).toHaveValue('')
  expect(await title.getAttribute('placeholder')).toBe(placeholder)
  await expect(page.getByRole('button', { name: '开始分析' })).toBeDisabled()
  await objective.fill('甲的问题')
  await expect(title).toHaveValue('')
  expect(await title.getAttribute('placeholder')).toBe(placeholder)
  await title.fill('自定义名称')
  await page.locator('.domain-picker').click()
  await page.locator('.t-select-option:visible').filter({ hasText: '业务域乙' }).click()
  await expect(objective).toHaveValue('')
  await expect(title).toHaveValue('')
  await objective.fill('乙的问题')
  await expect(title).toHaveValue('')
  await expect(page.getByRole('button', { name: '开始分析' })).toBeDisabled()
  await title.fill('乙的查询')
  await page.getByRole('button', { name: '知识中心', exact: true }).click()
  await expect(page.locator('.knowledge-page')).toBeVisible()
  await page.getByRole('button', { name: '查询工作台', exact: true }).click()
  await expect(page.getByRole('button', { name: '开始分析' })).toBeEnabled()
  await expect(objective).toHaveValue('乙的问题')
  await expect(title).toHaveValue('乙的查询')
  await page.locator('.domain-picker').click()
  await page.locator('.t-select-option:visible').filter({ hasText: '业务域甲' }).click()
  await expect(objective).toHaveValue('甲的问题')
  await expect(title).toHaveValue('自定义名称')
  expect(writes).toEqual([])
})

test('manual title is required for shortcut submission, preserves the original request and chart order', async ({ page }) => {
  const writes = await open(page)
  const question = '每月总数\n按月倒序'
  const field = page.getByRole('textbox', { name: '查询需求' })
  const name = page.getByRole('textbox', { name: '查询名称', exact: true })
  const submit = page.getByRole('button', { name: '开始分析' })
  await expect(name).toBeVisible()
  expect((await name.boundingBox())!.y).toBeLessThan((await field.boundingBox())!.y)
  await field.fill(question)
  await expect(name).toHaveValue('')
  await expect(submit).toBeDisabled()
  await field.press('Control+Enter')
  await name.fill('   ')
  await expect(submit).toBeDisabled()
  await field.press('Control+Enter')
  await field.press('Meta+Enter')
  expect(writes).toEqual([])
  const title = '月度订单统计'
  await name.fill(title)
  await expect(submit).toBeEnabled()
  await field.press('Control+Enter')
  await expect(page.locator('.result-table')).toBeVisible()
  expect(writes).toEqual([
    { path: '/sessions', body: { title, domain: 'one', requirement_form: { title, objective: question, scope: '', time_range: '', output: '' } } },
    { path: '/sessions/s/messages', body: { question, mode: 'new' } },
  ])
  await expect(page.locator('.request-copy')).toBeHidden()
  await page.locator('.requirements > summary').click()
  await expect(page.locator('.request-copy')).toHaveText(question)
  await page.getByRole('button', { name: '趋势', exact: true }).click()
  await expect(page.getByRole('slider')).toHaveAttribute('aria-valuetext', '2026-03，3')
  await page.getByRole('slider').press('ArrowLeft')
  await expect(page.getByRole('slider')).toHaveAttribute('aria-valuetext', '2026-02，2')
  await page.getByRole('button', { name: '表格', exact: true }).click()
  await expect(page.locator('tbody tr').first().locator('td').first()).toHaveText('2026-03')
  expect(writes).toHaveLength(2)
})

test('small screens retain navigation, manual titles and verbatim SQL copy', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 })
  await page.addInitScript(() => {
    let copied = ''
    Object.defineProperty(navigator, 'clipboard', { value: {
      writeText: async (text: string) => { copied = text },
      readText: async () => copied,
    } })
  })
  const writes = await open(page)
  await page.getByRole('button', { name: '切换业务域和查询记录' }).click()
  await expect(page.locator('.domain-picker')).toBeVisible()
  await page.getByRole('button', { name: '关闭查询记录' }).click()
  const name = page.getByRole('textbox', { name: '查询名称', exact: true })
  await name.fill('自定义名称')
  await page.getByRole('textbox', { name: '查询需求' }).fill('每月总数')
  await expect(name).toHaveValue('自定义名称')
  await page.getByRole('button', { name: '开始分析' }).click()
  await page.getByRole('button', { name: '查看本次查询的执行记录' }).click()
  await page.getByRole('button', { name: '查询语句', exact: true }).click()
  await page.getByRole('button', { name: '复制 SQL' }).click()
  await expect(page.getByText('已复制', { exact: true })).toBeVisible()
  expect(await page.evaluate(() => navigator.clipboard.readText())).toBe(sql)
  expect(writes[0].body).toMatchObject({ title: '自定义名称' })
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(390)
})
