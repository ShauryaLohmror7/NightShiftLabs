import {expect, test} from "@playwright/test"

// Exercise browser controls with intercepted test responses. No platform controller is contacted.
test("an approved package stays pinned across a lost offer receipt", async ({page}) => {
  const pkg = {experiment_id:"controller-test-record",plan_version:"approved-test-version",
    slug:"w90-test",revision:"a".repeat(64),team:"test-team",device_set:"sim-1"}
  const record = {experiment_id:pkg.experiment_id,title:"Controller UI test",mode:"platform"}
  const keys:string[]=[]
  await page.route("**/api/experiments", route=>route.fulfill({json:[record]}))
  await page.route("**/api/platform/packages", route=>route.fulfill({json:[pkg]}))
  await page.route("**/platform-capability?*", route=>route.fulfill({json:{...pkg,state:"ready",available:true,package:pkg}}))
  const receipt={run_id:"test-job",source:"platform",plan_version:pkg.plan_version,status:"queued"}
  await page.route("**/api/experiments/*/execute", async route=>{
    expect(route.request().postDataJSON()).toEqual({plan_version:pkg.plan_version})
    keys.push(route.request().headers()["idempotency-key"])
    if(keys.length===1) await route.fulfill({status:503,json:{message:"Test receipt interrupted"}})
    else await route.fulfill({status:202,json:receipt})
  })
  await page.route("**/api/runs/test-job/context", route=>route.fulfill({json:{...receipt,experiment_id:pkg.experiment_id}}))
  await page.goto("/lab?new=1")
  await page.getByLabel("Active experiment",{exact:true}).selectOption({label:"w90-test · sim-1 · aaaaaaaa"})
  const start=page.getByRole("button",{name:"Queue approved platform run"})
  await start.click()
  await expect(page.getByRole("alert").filter({hasText:"Test receipt interrupted"})).toBeVisible()
  await page.reload()
  await start.click()
  await expect(page).toHaveURL(/run=test-job/)
  expect(keys[0]).toBeTruthy()
  expect(keys[1]).toBe(keys[0])
})

test("a platform experiment with no controller approval stays read-only", async ({page})=>{
  const id="read-only-test",version="v1"
  await page.route("**/api/experiments",route=>route.fulfill({json:[{experiment_id:id,title:"Preview",mode:"platform"}]}))
  await page.route("**/platform-capability?*",route=>route.fulfill({json:{experiment_id:id,plan_version:version,state:"read_only",available:false,package:null}}))
  await page.goto("/lab?experiment="+id+"&version="+version)
  await expect(page.getByText("This preview receives published platform runs.",{exact:false})).toBeVisible()
  await expect(page.getByRole("button",{name:"Queue approved platform run"})).toHaveCount(0)
})

test("operator access is bound to the exact pending platform form", async ({page})=>{
  const run="test-operator-job", form="test-lot", experiment="test-operator-record", version="review-v1"
  const snapshot={run_id:run,source:"platform",plan_version:version,status:"awaiting_operator",pending_form:{
    form_id:form,prompt:"Enter the test lot",fields_schema:{type:"object",properties:{lot:{type:"string",title:"Lot"}},required:["lot"]}}}
  let permit=false
  await page.route("**/api/runs/"+run+"/context",route=>route.fulfill({json:{...snapshot,experiment_id:experiment}}))
  await page.route("**/api/runs/"+run,route=>route.fulfill({json:snapshot}))
  await page.route("**/operator-capability",route=>route.fulfill({json:{
    run_id:run,available:true,state:"ready",form_id:permit?form:"some-older-form"}}))
  const responses:unknown[]=[]
  await page.route("**/operator-responses",route=>{
    responses.push(route.request().postDataJSON())
    return route.fulfill({json:{...snapshot,status:"completed",pending_form:null}})
  })
  await page.goto("/operator?"+new URLSearchParams({experiment,version,run}))
  const submit=page.getByRole("button",{name:"Confirm and submit"})
  await expect(submit).toBeDisabled()
  permit=true
  await page.getByRole("button",{name:"Refresh run"}).click()
  await expect(submit).toBeEnabled()
  await page.locator('input[name="lot"]').fill("ui-test-lot")
  await submit.click()
  await expect(page.getByText("The run has ended.")).toBeVisible()
  expect(responses).toEqual([{form_id:form,answers:{lot:"ui-test-lot"}}])
})
