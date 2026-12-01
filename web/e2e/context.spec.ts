import { expect, test } from "@playwright/test"

test("selected experiment survives navigation and reload; new intake clears its run context", async ({page,request})=>{
  const sample = await request.post("/api/experiments", {data:{mode:"local_mock",protocol_text:"Inspect the empty carrier and record the operator note."}})
  expect(sample.status()).toBe(201)
  const {experiment_id:id} = await sample.json()
  await page.goto("/studio?new=1")
  const selection=page.getByRole("combobox",{name:"Active experiment",exact:true})
  await selection.selectOption(id)
  await expect(page).toHaveURL(new RegExp("experiment="+id))
  const nav=page.getByRole("navigation",{name:"Experiment workflow"})
  for(const entry of ["Planner","ChaosLab","Optimizer","Mission Control","Operator Console","Results","Protocol Studio"]){
    if (["Planner","Optimizer","Operator Console","Results"].includes(entry)) {
      await page.getByRole("button",{name:"Workspace tools",exact:true}).click()
      await page.getByRole("dialog",{name:"Workspace tools"}).getByRole("link",{name:entry,exact:true}).click()
      await expect(page.getByRole("button",{name:"Workspace tools"})).toContainText(entry)
    } else {
      await nav.getByRole("link",{name:entry,exact:true}).click()
      await expect(nav.getByRole("link",{name:entry,exact:true})).toHaveAttribute("aria-current","page")
    }
    await expect(selection).toHaveValue(id)
    expect(new URL(page.url()).searchParams.get("experiment")).toBe(id)
  }
  await page.goto("/reports")
  await expect(page).toHaveURL(new RegExp("experiment="+id))
  await page.reload()
  await expect(page.getByText("This experiment has no selected run.")).toBeVisible()
  await page.getByRole("link",{name:"New experiment",exact:true}).click()
  await expect(page.getByLabel("Protocol text",{exact:true})).toBeVisible()
  await expect(selection).toHaveValue("")
  await page.goto("/studio")
  await expect(page.getByLabel("Protocol text",{exact:true})).toBeVisible()
  expect(new URL(page.url()).searchParams.has("experiment")).toBe(false)
})
