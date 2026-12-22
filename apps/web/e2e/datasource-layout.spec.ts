import {test,expect} from '@playwright/test'

test('incomplete relationship analysis retains results and offers checkpoint resume',async({page})=>{
  let job:any={id:'partial',status:'completed_with_pending',phase:'incomplete',progress:100,
    details:{technical_incomplete:true,checkpoint_ref:'saved',incomplete_count:1}}
  let resumes=0
  await page.route('**/api/v1/**',route=>{
    const path=new URL(route.request().url()).pathname
    if(path==='/api/v1/datasources')return route.fulfill({json:[{id:'source',name:'测试数据源',type:'postgresql',status:'healthy',objects:2}]})
    if(path.endsWith('/onboarding/partial/resume')){
      resumes++;job={...job,status:'profiling',phase:'comparing',progress:100}
      return route.fulfill({json:job})
    }
    if(path.endsWith('/onboarding'))return route.fulfill({json:job})
    if(path.endsWith('/connection'))return route.fulfill({json:{host:'localhost',database:'fixture',username:'reader'}})
    if(path.endsWith('/tables'))return route.fulfill({json:{items:[],total:0}})
    return route.fulfill({json:[]})
  })
  await page.goto('/datasources')
  await page.locator('.source-item').filter({hasText:'测试数据源'}).click()
  await expect(page.locator('.task-state')).toHaveCount(0)
  await page.getByRole('button',{name:'关联关系',exact:true}).click()
  await expect(page.locator('.relations-workspace .task-state')).toContainText('部分未完成')
  await expect(page.locator('.task-panel')).toContainText('原生效关系保留')
  await page.getByRole('button',{name:'继续上次分析',exact:true}).click()
  await expect(page.locator('.task-panel')).toContainText('进行中')
  await expect(page.locator('.task-panel .t-progress')).toHaveCount(0)
  await expect(page.locator('.task-panel')).not.toContainText('100%')
  await expect(page.getByRole('button',{name:'查看进度',exact:true})).toBeEnabled()
  await expect(page.getByRole('button',{name:'继续上次分析',exact:true})).toBeDisabled()
  expect(resumes).toBe(1)
})

test('cards open a full workspace and data source creation stays in an isolated dialog',async({page})=>{
  await page.setViewportSize({width:1920,height:1080})
  const sources:any[]=[{id:'existing',name:'已有数据源',type:'postgresql',status:'healthy',objects:3}]
  let created:any,tests=0
  const detailsRequested:string[]=[]
  await page.route('**/api/v1/**',route=>{
    const path=new URL(route.request().url()).pathname
    if(path==='/api/v1/datasource-products')return route.fulfill({json:[{id:'postgresql',label:'PostgreSQL',port:5432}]})
    if(path==='/api/v1/datasources'&&route.request().method()==='POST'){
      created=route.request().postDataJSON();sources.push({id:'new',name:created.name,type:'postgresql',status:'healthy',objects:0});return route.fulfill({json:{id:'new'}})
    }
    if(path==='/api/v1/datasources')return route.fulfill({json:sources})
    if(/\/(connection|analysis-scope|tables|relationships|dictionary)$/.test(path)) detailsRequested.push(path)
    if(path.endsWith('/tables'))return route.fulfill({json:{items:[{id:'public.events',schema:'public',name:'events',column_count:1}],total:1}})
    if(path.endsWith('/tables/detail'))return route.fulfill({json:{schema:'public',name:'events',columns:[{name:'event_id',type:'integer'}]}})
    if(path.endsWith('/test'))return route.fulfill({json:{version:'16'}})
    if(path.endsWith('/connection'))return route.fulfill({json:{host:'original-host',database:'original-db',username:'reader',port:5432}})
    if(path.endsWith('/onboarding'))return route.fulfill({json:{id:'done',status:'completed',phase:'metadata_complete',progress:100}})
    if(path==='/api/v1/datasource-connection-test'){tests++;return route.fulfill({json:{test_receipt:'valid-receipt',database:'fixture',version:'16'}})}
    return route.fulfill({json:[]})
  })
  await page.goto('/datasources')
  const existing=page.locator('.source-item').filter({hasText:'已有数据源'})
  const workspace = page.locator('.source-form-panel')
  const title = (name:string) => page.getByRole('button',{name:'切换数据源，当前为'+name,exact:true})
  const back = page.getByRole('button',{name:'返回数据源目录',exact:true})
  await expect(existing.locator('.entry-name')).toHaveText('已有数据源')
  await expect(workspace).toBeHidden()
  expect(detailsRequested).toEqual([])
  await existing.click()
  await expect(title('已有数据源')).toBeVisible()
  await expect(page.locator('.source-directory')).toBeHidden()
  await expect(workspace).toBeVisible()
  const box=await workspace.boundingBox()
  expect(box!.x+box!.width).toBeGreaterThan(1840)
  expect(box!.width).toBeGreaterThan(1920 * 0.75)
  await expect(workspace.getByRole('button',{name:/数据表/})).toHaveAttribute('aria-pressed','true')
  await expect(workspace.getByRole('button',{name:'关联关系',exact:true})).toBeVisible()
  await expect(workspace.getByRole('button',{name:'数据字典',exact:true})).toBeVisible()
  await expect(workspace.locator('.scan-outcome')).toHaveText('扫描表信息成功')
  const table = workspace.getByRole('table',{name:'表目录'}).getByRole('row').filter({hasText:'events'})
  await expect(table.getByText('events',{exact:true})).toBeVisible()
  await expect(table.locator('.table-identity small')).toContainText('public')
  await expect(page.locator('.t-drawer:visible')).toHaveCount(0)
  await table.getByRole('button',{name:'查看 Schema',exact:true}).click()
  const schema = page.locator('.t-drawer:visible')
  await expect(schema).toHaveCount(1)
  await expect(schema).toContainText('event_id')
  await schema.getByRole('button',{name:/返回表目录/}).click()
  await expect(schema).toHaveCount(0)
  await expect(table).toBeVisible()
  await expect(page.getByText('original-db',{exact:true})).toBeHidden()
  await page.getByRole('button',{name:'连接详情',exact:true}).click()
  const connection = page.locator('.t-dialog:visible')
  await expect(connection).toContainText('original-host')
  await expect(connection.getByText('original-db',{exact:true})).toBeVisible()
  await expect(connection.getByText('reader',{exact:true})).toBeVisible()
  await connection.getByRole('button',{name:'测试连接',exact:true}).click()
  await expect(connection).toContainText('连接成功')
  await connection.locator('.form-actions').getByRole('button',{name:'关闭',exact:true}).click()
  await expect(connection).toHaveCount(0)
  await expect(page.getByRole('button',{name:/^(添加数据源|编辑名称|删除数据源)$/})).toHaveCount(0)
  await expect(page.getByRole('button',{name:/的更多操作$/})).toHaveCount(0)
  await back.click()
  await expect(existing).toBeVisible()
  await page.getByRole('button',{name:'添加数据源',exact:true}).click()
  let dialog=page.locator('.t-dialog:visible')
  await expect(dialog.getByRole('button',{name:'创建数据源',exact:true})).toBeDisabled()
  await dialog.getByRole('textbox',{name:'数据源名称',exact:true}).fill('取消的草稿')
  await expect(existing).toBeVisible()
  await dialog.getByRole('button',{name:'取消',exact:true}).click()
  await expect(dialog).toHaveCount(0)
  await expect(existing).toBeVisible()
  await page.getByRole('button',{name:'添加数据源',exact:true}).click()
  dialog=page.locator('.t-dialog:visible')
  await expect(dialog.getByRole('textbox',{name:'数据源名称',exact:true})).toHaveValue('')
  await dialog.getByRole('textbox',{name:'数据源名称',exact:true}).fill('新数据源')
  await dialog.getByRole('textbox',{name:'数据库地址',exact:true}).fill('new-host')
  await dialog.getByRole('button',{name:'测试连接',exact:true}).click()
  await expect(dialog.getByRole('button',{name:'创建数据源',exact:true})).toBeEnabled()
  await dialog.getByRole('textbox',{name:'数据库地址',exact:true}).fill('changed-host')
  await expect(dialog.getByRole('button',{name:'创建数据源',exact:true})).toBeDisabled()
  await dialog.getByRole('button',{name:'测试连接',exact:true}).click()
  await expect(dialog.getByRole('button',{name:'创建数据源',exact:true})).toBeEnabled()
  await dialog.getByRole('button',{name:'创建数据源',exact:true}).click()
  await expect(title('新数据源')).toBeVisible()
  await expect(page.locator('.source-directory')).toBeHidden()
  await back.click()
  await expect(existing).toBeVisible()
  await expect(page.locator('.source-item').filter({hasText:'新数据源'})).toBeVisible()
  await expect(workspace).toBeHidden()
  expect(tests).toBe(2)
  expect(created.test_receipt).toBe('valid-receipt')
  expect(created.connection.host).toBe('changed-host')
})

test('polling checks active jobs only and stops after completion',async({page})=>{
  const calls:Record<string,number>={active:0,idle:0,list:0}
  let busy=0,peak=0
  await page.route('**/api/v1/**',async route=>{
    const path=new URL(route.request().url()).pathname
    if(path==='/api/v1/datasources'){
      calls.list++;return route.fulfill({json:[{id:'active',name:'运行库',type:'postgresql',status:'healthy',objects:2},
        {id:'idle',name:'空闲库',type:'postgresql',status:'healthy',objects:1}]})
    }
    if(path.endsWith('/onboarding')){
      const id=path.includes('/active/')?'active':'idle';calls[id]++
      if(id==='idle')return route.fulfill({status:404,json:{detail:'no task'}})
      busy++;peak=Math.max(peak,busy)
      if(calls.active>1)await new Promise(resolve=>setTimeout(resolve,4000))
      busy--
      return route.fulfill({json:{id:'job',status:calls.active===1?'profiling':'completed',phase:calls.active===1?'comparing':'complete',progress:calls.active===1?54:100}})
    }
    if(path.endsWith('/connection'))return route.fulfill({json:{host:'localhost',database:'fixture',username:'reader'}})
    if(path.endsWith('/tables'))return route.fulfill({json:{items:[],total:0}})
    return route.fulfill({json:[]})
  })
  await page.goto('/datasources')
  await page.locator('.source-item').filter({hasText:'运行库'}).click()
  await page.getByRole('button',{name:'关联关系',exact:true}).click()
  await expect(page.locator('.task-panel')).toContainText('进行中')
  await expect(page.locator('.task-panel')).toContainText('关联关系已更新',{timeout:15000})
  expect(calls.active).toBe(2);expect(calls.idle).toBe(1);expect(peak).toBe(1)
  const completed={...calls}
  await page.waitForTimeout(3500)
  expect(calls).toEqual(completed)
})

test('table scans show terminal outcomes and preserve the relationship task', async ({ page }) => {
  const relationship = { id: 'analysis', status: 'cancelled', phase: 'cancelled', progress: 44 }
  let current: Record<string, any> = relationship
  await page.route('**/api/v1/**', route => {
    const url = new URL(route.request().url())
    if (url.pathname.endsWith('/datasources')) {
      return route.fulfill({ json: [{ id: 'source', name: '演示数据源', type: 'postgresql', status: 'healthy', objects: 2 }] })
    }
    if (url.pathname.endsWith('/rescan')) {
      current = { id: 'scan', status: 'scanning', phase: 'scanning', progress: 32, details: { metadata_only: true } }
      return route.fulfill({ json: current })
    }
    if (url.pathname.endsWith('/onboarding')) {
      return route.fulfill({ json: url.searchParams.has('relationships_only') ? relationship : current })
    }
    if (url.pathname.endsWith('/tables')) return route.fulfill({ json: { items:[], total:0 } })
    return route.fulfill({ json: url.pathname.endsWith('/connection') ? {} : [] })
  })

  await page.goto('/datasources')
  await page.locator('.source-item').filter({hasText:'演示数据源'}).click()
  const panel = page.locator('.task-panel')
  const rescan = panel.getByRole('button', { name: '重新扫描表信息', exact: true })
  const checkRelationshipTask = async () => {
    await expect(panel.locator('.task-state')).toHaveCount(0)
    await page.getByRole('button',{name:'关联关系',exact:true}).click()
    await expect(panel.locator('.relations-workspace .task-state')).toContainText('已取消')
    await expect(panel).not.toContainText('44%')
    await page.getByRole('button',{name:/^数据表/}).click()
  }
  await Promise.all([page.waitForResponse(response => response.url().endsWith('/rescan')), rescan.click()])
  await expect(rescan).toBeDisabled()
  await expect(rescan).toHaveAttribute('aria-busy', 'true')
  const scanning = panel.getByRole('progressbar', { name: '正在扫描表信息' })
  await expect(scanning).toBeVisible()
  expect(await scanning.evaluate(el => getComputedStyle(el, '::after').animationName)).not.toBe('none')
  await expect(rescan).toContainText('正在扫描表信息')
  await checkRelationshipTask()
  await expect(panel).not.toContainText('32%')
  await expect(panel.locator('.scan-outcome')).toHaveCount(0)
  current = { ...current, status: 'completed', phase: 'metadata_complete', progress: 100 }
  await expect(panel.locator('.scan-outcome')).toHaveText('扫描表信息成功')
  await expect(scanning).toHaveCount(0)
  await expect(rescan).toBeEnabled()
  await page.reload()
  await page.locator('.source-item').filter({hasText:'演示数据源'}).click()
  await checkRelationshipTask()
  await Promise.all([page.waitForResponse(response => response.url().endsWith('/rescan')), rescan.click()])
  current = { ...current, status: 'failed', phase: 'failed', error: '连接不可用' }
  await expect(panel.locator('.scan-outcome')).toHaveText('扫描表信息失败：连接不可用')
  await expect(scanning).toHaveCount(0)
  await expect(rescan).toHaveAttribute('aria-busy', 'false')
  await checkRelationshipTask()
})

test('小屏数据源卡片只读取在线连接，计数和搜索不包含历史导入', async ({page}) => {
  await page.setViewportSize({width:390, height:840})
  const sources = Array.from({length:19}, (_,index) => ({
    id:'s'+index, name:'交易明细'+index, type:index ? 'postgresql' : 'mysql',
    status:'healthy', objects:5, last_scan_at:'2026-12-10T14:10:12',
  }))
  await page.route('**/api/v1/**', route => {
    const path = new URL(route.request().url()).pathname
    if (path === '/api/v1/datasources') return route.fulfill({json:sources})
    if (path.endsWith('/onboarding')) return route.fulfill({json:{id:'scan',status:'completed',phase:'metadata_complete'}})
    if (path.endsWith('/connection')) return route.fulfill({json:{host:'test-db'}})
    if (path.endsWith('/tables')) return route.fulfill({json:{items:[],total:0}})
    if (path.endsWith('/analysis-scope')) return route.fulfill({json:{table_ids:null,selected:5,total:5}})
    return route.fulfill({json:[]})
  })
  await page.goto('/datasources')
  const directory = page.locator('.source-directory')
  const rows = directory.locator('.source-item')
  const count = directory.locator('.directory-label span')
  const search = directory.getByPlaceholder('搜索数据源')
  await expect(rows).toHaveCount(sources.length)
  await expect(count).toHaveText('19')
  await expect(page.locator('.directory-filters')).toHaveCount(0)
  await expect(rows.first().getByText('mysql',{exact:true})).toBeVisible()
  await expect(rows.first().getByText(/2026-12-10 14:10/)).toBeVisible()
  await rows.first().click()
  await expect(page.locator('.source-form-panel')).toBeVisible()
  await page.evaluate(() => window.dispatchEvent(new Event('focus')))
  await page.getByRole('button',{name:'返回数据源目录'}).click()
  await expect(rows.first()).toBeFocused()
  await search.fill('mysql')
  await expect(rows).toHaveCount(1)
  await expect(count).toHaveText('1')
  await search.fill('归档数据')
  await expect(page.getByText('没有匹配的数据源')).toBeVisible()
  await expect(count).toHaveText('0')
  await page.getByRole('button',{name:'清除筛选'}).click()
  await expect(rows).toHaveCount(sources.length)
  await expect(page.locator('.source-form-panel')).toBeHidden()
  expect(await directory.evaluate(el => el.scrollWidth <= el.clientWidth)).toBe(true)
})
