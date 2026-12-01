// Browser-only fixtures. No collector, evidence store or platform connection is used.
import test from "node:test"
import assert from "node:assert/strict"
import { chromium } from "@playwright/test"

test("fixture-only captured joint samples take precedence at their clock and remain visible as stale history", async () => {
  const br = await chromium.launch()
  const page = await br.newPage({ viewport: { width: 390, height: 844 }, reducedMotion: "reduce" })
  try {
    const remote = "00000000-0000-4000-8000-000000000033", controller = "fixture-controller"
    const at = ms => new Date(Date.UTC(2020,0,1)+ms).toISOString()
    const base = {controller_run_id:controller, platform_run_id:remote, experiment_id:"fixture", team_name:"fixture-team",
      device_set:"sim-1", workflow_slug:"w07-kinetic-read", plan_version:"v1", source:"platform"}
    const event = (sequence, timestamp, kind, payload) => ({schema_version:"1", event_id:"event-"+sequence,
      run_id:controller, source:"platform", plan_version:"v1", sequence, timestamp, kind,payload})
    const capture = {...base, run_id:controller, level:6, status:"completed", start_time:at(0),end_time:at(6000),
      timeline:[],events:[event(1,at(0),"remote_identity",{receipt:"started"}),event(2,at(6000),"run_state",{status:"COMPLETED"})]}
    const device = {id:"fixture-device",service_id:remote,display_name:"PF400 750 mm, extended reach, on rail - Sim 1"}
    const session = {...base,session_id:"fixture-session",kind:"pf400.joint_positions",start_event_id:"event-1",
      status:"duration_limit",stale_after_ms:3000,started_at:at(0),updated_at:at(5000),device,samples:[
        {sequence:1,received_at:at(500),sensor_at:null,joints:{rail:-321,column:95,shoulder:15,elbow:220,wrist:-80,gripper:124}},
        {sequence:2,received_at:at(2000),sensor_at:null,joints:{rail:0,column:110,shoulder:0,elbow:180,wrist:90,gripper:133}}]}
    await page.route("**/api/levels/6/captures/"+remote,route=>route.fulfill({json:capture}))
    await page.route("**/api/workcell/runs/"+remote+"/joint-positions",route=>route.fulfill({json:{sessions:[session]}}))
    // The global experiment selector does not need any personal or genuine run records for this test.
    await page.route("**/api/levels",route=>route.fulfill({json:{levels:[]}}))
    await page.goto((process.env.NIGHTSHIFT_LAB_URL ?? "http://127.0.0.1:3100/lab").split("?")[0]+"?level=6&capture="+remote)
    const panel=page.getByRole("region",{name:"Measured PF400 joint positions"})
    await panel.getByText("No sample at this time",{exact:true}).waitFor()
    await page.getByRole("button",{name:"Replay measured joints"}).click()
    await page.getByText("Measured rail · -321 mm",{exact:true}).waitFor()
    assert.match(await panel.innerText(),/fixture-session\/1/)
    await page.getByText("Measured rail · 0 mm",{exact:true}).waitFor()
    assert.match(await panel.innerText(),/fixture-session\/2/)
    await page.getByRole("slider").fill("1")
    await panel.getByText("Last sample · stale",{exact:true}).waitFor()
    await page.getByText("Last measured rail · stale · 0 mm",{exact:true}).waitFor()
    assert.equal(await page.locator('[data-pose="last-measured"]').count(),1)
    assert.equal(await page.getByText(/^Measured rail ·/).count(),0)
    assert.equal(await page.locator("canvas").count(),0)
  } finally {await br.close()}
})
