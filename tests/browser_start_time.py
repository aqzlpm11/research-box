"""Check service-local start ordering online and in the sealed offline snapshot."""
from datetime import datetime, timezone
from unittest.mock import patch

from src.research_box import commands
from .browser_assets import open_offline
from .browser_session import browser_case


def main():
    with browser_case("rbstart") as (case, cli, run, profile):
        case.open_project()
        env = case.environment()

        def stamp(time):
            return datetime.fromisoformat("2026-04-09T" + time).astimezone().isoformat()

        for i, value in enumerate(["11:15:10", "10:41:20", "12:42:30", "12:17:00", "10:35:00",
                                   "2026-04-09", "未知"], 1):
            case.send("experiment", project=case.project, title="实验"+str(i),
                      occurred_at=stamp(value) if ":" in value else value)
        rev = 1
        foreign = datetime.fromisoformat(stamp("00:30:00")).astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
        for value in ["2026-04-09", "2026-04-08", stamp("00:10:00"), foreign, stamp("00:00:00"),
                      "未知", stamp("01:02:03.456789"), stamp("01:02:03.456788"), "未知", "2026-04-08"]:
            with patch.object(commands, "check_start"):
                case.send("run", target="E001", rev=rev, inputs=[env], title="运行"+str(rev),
                          occurred_at=value)
            rev += 1
        cli("open", f"http://127.0.0.1:{case.harness.port}/#records/E001", "--browser=chrome", "--profile=" + profile)
        order = """
        const sort=page.locator('#order');
        const ids=async()=>page.locator('#list tr[data-record]').evaluateAll(rows=>rows.map(r=>r.dataset.record));
        await sort.selectOption('date');
        if((await ids()).join()!=='E003,E004,E001,E002,E005,E006,E007')throw Error('order '+await ids());
        if(!await page.locator('#list [data-record="E001"] [aria-current="true"]').count())throw Error('selection');
        await page.locator('#timeline').click();
        const runs=await page.locator('details.run').evaluateAll(rows=>rows.map(r=>r.id.split('/')[1]));
        if(runs.join()!=='R2,R10,R5,R3,R4,R8,R7,R1,R6,R9')throw Error('timeline '+runs);
        await page.locator('details.run').getByText('2026-04-09 00:30:00',{exact:true}).waitFor();
        if((await page.locator('details.run>summary').allTextContents()).join().includes('.4567'))throw Error('fraction');
        """
        run(order+"""
        await page.locator('#list [aria-label="置顶 E007"]').click();
        await page.locator('#list [aria-label="取消置顶 E007"]').waitFor();
        if((await ids())[0]!=='E007')throw Error('pin');
        await page.locator('#list [aria-label="取消置顶 E007"]').click();
        await page.locator('#list [aria-label="置顶 E007"]').waitFor();
        await page.reload();
        if(await sort.inputValue()!=='date')throw Error('preference');
        await page.locator('#list [data-record="E006"] a').click();
        await page.getByText('标记已阅',{exact:true}).click();
        await page.getByText('仅看未阅 6').click();
        if((await ids()).join()!=='E003,E004,E001,E002,E005,E007')throw Error('filter '+await ids());
        await page.getByText('仅看未阅 6').click();
        """)
        open_offline(cli, (case.storage/"index.html").read_text(encoding="utf8"), "E001")
        run(order)
        cli("goto", f"http://127.0.0.1:{case.harness.port}/#records/E001/R4")
        run("""
        await page.locator('[id="E001/R4"]').getByText('编辑',{exact:true}).click();
        const dialog=page.locator('dialog[open]');
        await dialog.getByText('元数据',{exact:true}).click();
        const field=name=>dialog.locator('[name="'+name+'"]');
        const original='FOREIGN';
        if(await field('day').inputValue()!==original.slice(0,10)||await field('zone').inputValue()!=='Z'||
           (await field('time').inputValue()).slice(0,5)!==original.slice(11,16))throw Error('backfill');
        await field('time').fill('13:25');
        await field('zone').fill('');
        await dialog.getByText('保存',{exact:true}).click();
        await dialog.getByText(/开始时刻需要时区/).waitFor();
        await field('zone').fill('+08:00');
        await dialog.getByText('保存',{exact:true}).click();
        await dialog.waitFor({state:'hidden'});
        """.replace("FOREIGN",foreign))
        for i, stamp_value in enumerate(["未知", "2026-04-09", "2026-04-09T13:25:46+08:00"], 1):
            cli("goto", f"http://127.0.0.1:{case.harness.port}/#records/E006")
            run("""
            await page.getByText('补录运行',{exact:true}).click();
            const dialog=page.locator('dialog[open]');
            const field=name=>dialog.locator('[name="'+name+'"]');
            const save=dialog.getByText('保存补录',{exact:true});
            const day=field("day"), unknown=field("开始时间未知");
            if(!await day.isVisible()||await day.inputValue()||await unknown.isChecked())throw Error("default");
            await field('markdown').fill('# 补录CASE');
            await field('ref').selectOption('A001');
            await field('state').selectOption('未知');
            await save.click();
            await dialog.getByText(/请填写开始日期/).waitFor();
            if(!await day.evaluate(e=>e===document.activeElement)||await field("ref").inputValue()!=="A001"||
               await field("markdown").inputValue()!=="# 补录CASE")throw Error("lost form");
            await day.fill('2026-04-09');
            await unknown.check();
            for(const name of ['day','time','zone'])if(!await field(name).isDisabled())throw Error('disabled');
            if(CASE!==1){
              await unknown.uncheck();
              if(await day.inputValue()!=='2026-04-09')throw Error('lost date');
            }
            if(CASE===3){
              await field('time').fill('13:25:46');
              await save.click();
              await dialog.getByText(/开始时刻需要时区/).waitFor();
              await field('zone').fill('+08:00');
            }
            await save.click();
            await dialog.waitFor({state:'hidden'});
            await page.locator('[id="E006/RCASE"]').waitFor();
            """.replace("CASE",str(i)))
            row = case.harness.tool_ok("show", dict(id=f"E006/R{i}"))[0]
            case.assertEqual(row["occurred_at"], stamp_value)
        year = datetime.now().year
        for i, value in enumerate([f"{year}-06-01T00:00:01", f"{year}-06-01T00:00:59",
                                   f"{year}-06-02", f"{year-1}-07-02", None]):
            if value and "T" in value:
                value = datetime.fromisoformat(value).astimezone(timezone.utc).isoformat()
            case.send("experiment", project=case.project, markdown=f"# 目录{i}\n\n匹配上下文",
                      **(dict(occurred_at=value) if value else {}))
        case.send("run", target="E012", rev=1, inputs=[env], title="推算", occurred_at=f"{year}-06-03")
        compact = """
        const sort=page.locator('#order'), list=page.locator('#list');
        await sort.selectOption('date');
        const stamp=id=>list.locator('[data-record='+id+'] td:first-child .short-start');
        for(const [id,value] of Object.entries({E007:'—',E008:'06-01 00:00',E009:'06-01 00:00',
            E010:'06-02',E011:'PREV-07-02',E012:'06-03'})){
          if(await stamp(id).innerText()!==value||!await stamp(id).evaluate(e=>e.scrollWidth<=e.clientWidth))
            throw Error(id+' short time');
        }
        const ids=await list.locator('[data-record]').evaluateAll(rows=>rows.map(r=>r.dataset.record));
        if(ids.indexOf('E009')>ids.indexOf('E008')||!(await stamp('E009').getAttribute('title')).includes(':59')||
            !(await stamp('E012').getAttribute('title')).includes('据运行推算'))throw Error('precision');
        if((await list.innerText()).includes('匹配上下文'))throw Error('excerpt');
        await page.locator('#query').fill('匹配');
        await list.getByText(/匹配上下文/).first().waitFor();
        await page.locator('#query').fill('');
        await stamp('E008').waitFor();
        await sort.selectOption('id-asc');
        if(await list.locator('.short-start,.summary').count())throw Error('extra lines');
        """.replace("PREV", str(year-1)[-2:])
        cli("reload")
        run(compact)
        open_offline(cli, (case.storage/"index.html").read_text(encoding="utf8"), "E001")
        run(compact)
        saved = case.harness.tool_ok("show", dict(id="E001/R4"))[0]
        case.assertEqual(saved["occurred_at"], foreign[:10]+"T13:25:00+08:00")


if __name__ == "__main__":
    main()
