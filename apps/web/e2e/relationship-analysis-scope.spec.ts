import { expect, test } from '@playwright/test'

for (const hasAnalysis of [false, true]) {
  test(`${hasAnalysis ? "重新分析" : "首次分析"} · 跨页选择关联分析范围并显示增量数量`, async ({ page }) => {
    test.setTimeout(25_000)
    const tables = Array.from({ length: 22 }, (_, index) => ({
      id: `table_${index+1}`, name: `table_${index+1}`, column_count: 1,
    }))
    let selected: string[] | null = null
    const prefix = '/api/v1/datasources/source'

    await page.route('**/api/v1/**', route => {
      const url = new URL(route.request().url())
      const path = url.pathname
      if (path === '/api/v1/datasources') return route.fulfill({ json:[
        { id:'source', name:'测试库', type:'postgresql', status:'healthy', objects:22 },
      ] })
      if (path === prefix+'/onboarding') return hasAnalysis
        ? route.fulfill({ json:{id:'job',status:'completed',phase:'complete',progress:100} })
        : route.fulfill({ status:404, json:{} })
      if (path === prefix+'/connection') return route.fulfill({ json:{} })
      if (path === prefix+'/relationships/analysis-scope') {
        if (route.request().method() === 'PUT') selected = route.request().postDataJSON().table_ids
        return route.fulfill({ json:{ table_ids:selected, total:22, selected:selected?.length??22, incremental:selected?.length??0 } })
      }
      if (path === prefix+'/relationships') return route.fulfill({ json:{ items:[], total:0 } })
      if (path === prefix+'/tables') {
        const pageNumber = Number(url.searchParams.get('page'))
        const size = Number(url.searchParams.get('page_size'))
        return route.fulfill({ json:{ total:22, items:tables.slice((pageNumber-1)*size,pageNumber*size) } })
      }
      return route.fulfill({ json:[] })
    })

    await page.goto('/datasources')
    const source = page.locator('.source-item').filter({ hasText: '测试库' })
    await expect(source).toContainText('22 张')
    await source.click()
    await page.getByRole('button',{ name:'关联关系', exact:true }).click()
    const scope = page.locator('.analysis-scope-summary')
    await expect(scope).toBeVisible()
    await expect(scope).toHaveText('全部表')
    await expect(page.locator('.t-drawer:visible')).toHaveCount(0)
    await page.getByRole('button',{ name:'修改关联分析范围' }).click()
    const drawer = page.locator('.t-drawer:visible')
    await expect(drawer).toHaveCount(1)
    await drawer.getByText('指定表',{ exact:true }).click()
    await drawer.getByText('table_1',{ exact:true }).click()
    await drawer.locator('.t-pagination__btn-next:not(.t-is-disabled)').click()
    await drawer.getByText('table_21',{ exact:true }).click()
    await expect(drawer.getByText('已选 2 张表')).toBeVisible()
    await drawer.getByRole('button',{ name:'保存分析范围' }).click()
    await expect(drawer).toHaveCount(0)
    await expect(scope).toHaveText('已选 2 / 22 张表')
    await expect(scope).toBeVisible()
    expect(selected).toEqual(['table_1','table_21'])

    const analyze = page.getByRole('button',{ name:'AI构建关联关系',exact:true })
    await expect(analyze).toHaveText('AI构建关联关系')
    await analyze.click()
    await expect(page.getByText(/在 2 张已选表内召回。原有关系保留/)).toBeVisible()
  })
}
