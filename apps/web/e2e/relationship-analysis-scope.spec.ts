import { expect, test } from '@playwright/test'

test('跨页选择关联分析范围并显示增量数量', async ({ page }) => {
  test.setTimeout(25_000)
  const tables = Array.from({ length: 22 }, (_, index) => ({
    id: `table_${index+1}`, name: `table_${index+1}`, column_count: 1,
  }))
  let selected: string[] | null = null
  const prefix = '/api/v1/datasources/source'

  await page.route('**/api/v1/**', route => {
    const url = new URL(route.request().url())
    const path = url.pathname
    if (path === '/api/v1/datasources') return route.fulfill({
      json: [{ id:'source', name:'在线测试库', type:'postgresql', status:'healthy', objects:22 }],
    })
    if (path === prefix+'/onboarding') return route.fulfill({ status:404, json:{} })
    if (path === prefix+'/connection') return route.fulfill({ json:{} })
    if (path === prefix+'/relationships/analysis-scope') {
      if (route.request().method() === 'PUT') selected = route.request().postDataJSON().table_ids
      return route.fulfill({ json:{ table_ids:selected, total:22, selected:selected?.length??22, incremental:selected?.length??0 } })
    }
    if (path === prefix+'/tables') {
      const pageNumber = Number(url.searchParams.get('page'))
      const size = Number(url.searchParams.get('page_size'))
      return route.fulfill({ json:{ total:22, items:tables.slice((pageNumber-1)*size,pageNumber*size) } })
    }
    return route.fulfill({ json:[] })
  })

  await page.goto('/datasources')
  await expect(page.getByText('全部表（22 张）')).toBeVisible()
  await page.getByRole('button',{ name:'修改关联分析范围' }).click()
  const drawer = page.locator('.t-drawer:visible')
  await drawer.getByText('指定表',{ exact:true }).click()
  await drawer.getByText('table_1',{ exact:true }).click()
  await drawer.locator('.t-pagination__btn-next:not(.t-is-disabled)').click()
  await drawer.getByText('table_21',{ exact:true }).click()
  await expect(drawer.getByText('已选 2 张表')).toBeVisible()
  await drawer.getByRole('button',{ name:'保存分析范围' }).click()
  await expect(page.getByText('已选 2 / 22 张表')).toBeVisible()
  expect(selected).toEqual(['table_1','table_21'])

  await page.getByRole('button',{ name:'重新分析关联关系',exact:true }).click()
  await expect(page.getByText(/在 2 张已选表内召回。原有关系保留/)).toBeVisible()
})
