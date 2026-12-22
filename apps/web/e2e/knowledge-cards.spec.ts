import {test,expect,type Page} from '@playwright/test'

async function openDomain(page:Page,name:string){
  const rows=page.locator('.domain-directory .domain-row')
  await expect(rows).toHaveCount(2)
  await expect(page.locator('.switch-trigger')).toBeHidden()
  await expect(page.locator('.knowledge article')).toHaveCount(0)
  await rows.filter({has:page.getByText(name,{exact:true})}).click()
}

async function setup(page:Page,url="/ontology"){
  const bindings:Record<string,string[]>={one:['kb-a','kb-b'],two:['kb-a']}
  const writes:Array<{domain:string;ids:string[]}>=[],research:any[]=[]

  await page.route('**/api/v1/**',async route=>{
    const path=new URL(route.request().url()).pathname
    if(path==='/api/v1/knowledge/status')return route.fulfill({json:{status:'ready',api_key_configured:true,instance_url:'https://knowledge.invalid'}})
    if(path==='/api/v1/knowledge-bases')return route.fulfill({json:['a','b','c','d'].map((v,index)=>({id:'kb-'+v,name:['知识库甲','知识库乙','知识库丙','知识库丁'][index],type:'document',documents:2,description:'用于业务解释的资料'}))})
    if(path==='/api/v1/knowledge/document-formats')return route.fulfill({json:['docx','pptx','json','xmind']})
    if(path==='/api/v1/datasources')return route.fulfill({json:[]})
    if(path.endsWith('/relationships')||path.endsWith('/cross-source-analysis'))return route.fulfill({json:{items:[]}})
    if(path.includes('/ontology/configurations/'))return route.fulfill({json:{domain:path.split('/').pop(),name:path.endsWith('one')?'业务域一':'业务域二',objects:[],relations:[]}})
    if(path==='/api/v1/ontology/configurations')return route.fulfill({json:[{domain:'one',name:'业务域一'},{domain:'two',name:'业务域二'}]})
    const match=path.match(/\/ontology\/drafts\/(one|two)(\/knowledge-bases)?$/)
    if(match){
      const domain=match[1]!
      if(route.request().method()==='PATCH'){
        await new Promise(resolve=>setTimeout(resolve,120))
        bindings[domain]=route.request().postDataJSON().knowledgeBaseIds
        writes.push({domain,ids:[...bindings[domain]!]})
      }
      return route.fulfill({json:{domain,knowledgeBaseIds:bindings[domain]}})
    }
    if(path==='/api/v1/knowledge/research'){
      research.push(route.request().postDataJSON())
      return route.fulfill({json:{answer:'找到一个相关知识点',steps:[{kind:'search',summary:'已检索相关资料'}],evidence:[{chunk_id:'chunk',knowledge_base_id:'kb-a',title:'编号规则',summary:'按记录编号识别对应实体。',locator:'规则文档',revision:'v1'}]}})
    }
    return route.fulfill({json:{}})
  })
  await page.goto(url)
  if(url==='/ontology'){
    await openDomain(page,'业务域一')
    await expect(page.getByRole('button',{name:'切换业务域，当前为业务域一'})).toBeVisible()
    await expect(page.locator('.knowledge article')).toHaveCount(2)
  }
  return {bindings,writes,research}
}
test('binding multiple bases preserves current choices and other domains',async({page})=>{
  const {writes,bindings}=await setup(page)
  await page.getByRole('button',{name:/绑定知识库/}).click()
  const dialog=page.locator('.t-dialog:visible')
  await dialog.locator('.t-select').click()
  for(const name of ['知识库丙','知识库丁']){
    const option=page.locator('.t-select-option:visible').filter({hasText:name})
    if(!await option.count())await dialog.locator('.t-select').click()
    await option.click()
  }
  await dialog.locator('p').first().click()
  await dialog.getByRole('button',{name:'保存绑定'}).click()
  await expect(page.locator('.knowledge article')).toHaveCount(4)
  expect(writes).toEqual([{domain:'one',ids:['kb-a','kb-b','kb-c','kb-d']}])
  expect(bindings.two).toEqual(['kb-a'])
})
test('switching domains isolates the visible bindings',async({page})=>{
  await setup(page)
  await page.getByRole('button',{name:'切换业务域，当前为业务域一'}).click()
  await expect(page.locator('.domain-item[aria-current=true]')).toContainText('业务域一')
  await page.locator('.domain-item').filter({hasText:'业务域二'}).click()
  await expect(page.getByRole('button',{name:'切换业务域，当前为业务域二'})).toBeVisible()
  await expect(page.locator('.knowledge article')).toHaveCount(1)
  await page.reload()
  await openDomain(page,'业务域二')
  await expect(page.getByRole('button',{name:'切换业务域，当前为业务域二'})).toBeVisible()
  await expect(page.locator('.knowledge article')).toHaveCount(1)
  await expect(page.locator('.knowledge article')).toContainText('知识库甲')
})
test('retrieval uses a multiline drawer and the clicked binding only',async({page})=>{
  const {research}=await setup(page)
  await page.locator('.knowledge article').first().getByRole('button').click()
  await page.locator('.node-actions').getByRole('button',{name:'检索测试',exact:true}).click()
  const drawer=page.locator('.t-drawer:visible').filter({has:page.locator('.retrieval-test')})
  await expect(drawer).toContainText('业务域一 · 知识检索测试')
  await drawer.locator('textarea').fill('查询记录编号\n补充业务背景')
  await drawer.getByRole('button',{name:'开始检索',exact:true}).click()
  await expect(drawer.locator('.knowledge-points')).toContainText('编号规则')
  await expect(drawer.locator('.knowledge-points')).toContainText('按记录编号识别对应实体。')
  expect(research).toEqual([{query:'查询记录编号\n补充业务背景',knowledge_base_ids:['kb-a']}])
  await page.keyboard.press('Escape')
  await expect(drawer).toHaveCount(0)
  await page.locator('.knowledge article').nth(1).getByRole('button').click()
  await page.locator('.node-actions').getByRole('button',{name:'检索测试',exact:true}).click()
  await expect(drawer.locator('textarea')).toHaveValue('')
  await expect(drawer.locator('.knowledge-points')).toHaveCount(0)
})

test('unbinding one card preserves other knowledge bindings',async({page})=>{
  const {writes}=await setup(page)
  await page.locator('.knowledge article').first().getByRole('button').click()
  await page.locator('.node-actions').getByRole('button',{name:'解除绑定',exact:true}).click()
  await page.locator('.t-dialog:visible').getByRole('button',{name:'解除绑定',exact:true}).click()
  await expect(page.locator('.knowledge article')).toHaveCount(1)
  expect(writes).toEqual([{domain:'one',ids:['kb-b']}])
})

test('knowledge center opens a native document view without separate credentials',async({page})=>{
  await setup(page,'/knowledge')
  await expect(page.getByText('业务域绑定')).toHaveCount(0)
  await expect(page.getByRole('heading',{name:'知识中心'})).toBeVisible()
  await expect(page.getByRole('button',{name:'连接配置'})).toBeVisible()
  await expect(page.getByText('API Key',{exact:true})).not.toBeVisible()
  await page.locator('.summary').first().click()
  await expect(page.getByText('文档管理',{exact:true})).toBeVisible()
  await expect(page.locator('input[type=file]')).toHaveAttribute('accept','.docx,.pptx,.json,.xmind')
  await expect(page.getByRole('button',{name:'上传文档'})).toBeEnabled()
  await page.getByRole('button',{name:'‹ 全部知识库'}).click()
  await expect(page.locator('.summary')).toHaveCount(4)
})

test('wiki citations, protected attachments and graph controls',async({page})=>{
  await setup(page,'/knowledge')
  await page.route(/\/knowledge-bases\/kb-a\/wiki/,async route=>{
    const url=new URL(route.request().url())
    const first=url.searchParams.get('slug')==='a'
    const json=url.pathname.endsWith('/graph')
      ? {nodes:[{title:'指标定义',slug:'a',page_type:'concept',link_count:0}],edges:[]}
      : url.pathname.endsWith('/page')
        ? {title:first?'指标定义':'业务规则',content:first?'[[b|业务规则]] ![参考图](resource://image1)':'业务规则详情'}
        : {pages:[{title:'指标定义',slug:'a'}]}
    await route.fulfill({json})
  })
  await page.route('**/knowledge-bases/kb-a/resources/image1',route=>route.fulfill({status:404}))
  await page.locator('.summary').first().click()
  await page.getByRole('button',{name:'知识图谱'}).click()
  await page.getByRole('button',{name:'放大'}).click()
  await expect(page.locator('.controls output')).toHaveText('125%')
  await page.getByRole('button',{name:'适应画布'}).click()
  await expect(page.locator('.controls output')).toHaveText('100%')
  await page.getByRole('button',{name:'指标定义',exact:true}).click()
  await page.getByRole('link',{name:'业务规则'}).click()
  await expect(page.locator('.markdown')).toHaveText('业务规则详情')
  await page.getByRole('button',{name:/返回上一页/}).click()
  await expect(page.locator('.markdown')).not.toContainText('resource://')
  await page.getByRole('link',{name:/参考图/}).click()
  await expect(page.locator('.t-dialog:visible')).toContainText('无法打开附件')
})

test('删除文档后自动复核，旧列表不会让文档重新出现，删除失败保留文档',async({page})=>{
  await setup(page,'/knowledge')
  const keep = {id:'keep',file_name:'保留文档.docx',parse_status:'completed'}
  const remove = {id:'remove',file_name:'待删文档.docx',parse_status:'completed'}
  let deleted = false, checks = 0
  await page.route('**/knowledge-bases/kb-a/knowledge?*',route=>{
    const documents = deleted && ++checks >= 2 ? [keep] : [remove,keep]
    return route.fulfill({json:{documents,total:documents.length,page:1,page_size:20}})
  })
  await page.route('**/api/v1/knowledge/remove',route=>{
    expect(route.request().method()).toBe('DELETE')
    deleted = true
    return route.fulfill({json:{id:remove.id}})
  })
  await page.route('**/api/v1/knowledge/keep',route=>route.fulfill({status:502,json:{detail:'删除请求失败'}}))
  await page.locator('.summary').first().click()
  const docs = page.locator('.documents .doc')
  const confirm = page.locator('.t-dialog:visible').getByRole('button',{name:'删除',exact:true})
  await expect(docs).toHaveCount(2)
  await docs.first().getByRole('button',{name:'删除'}).click()
  await confirm.click()
  await expect(page.getByText(/正在更新文档列表/)).toBeVisible()
  await expect(docs).toHaveCount(1)
  await expect(docs).toContainText(keep.file_name)
  await expect(page.getByText(/正在更新文档列表/)).toHaveCount(0)
  expect(checks).toBe(2)
  await docs.getByRole('button',{name:'删除'}).click()
  await confirm.click()
  await expect(page.getByText('删除请求失败')).toBeVisible()
  await expect(docs).toContainText(keep.file_name)
})
