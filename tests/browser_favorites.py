"""Owner-only experiment stars and intersecting directory filters."""
from .browser_assets import open_offline
from .browser_session import browser_case


def main():
    with browser_case("rbfavorites") as (case, cli, run, profile):
        case.open_project()
        env = case.environment()
        for i in range(1, 4):
            case.send("experiment", project=case.project, markdown=f"# 实验 {i}")
        for key in ("E001", "E002"):
            case.send("run", target=key, rev=1, inputs=[env], occurred_at="未知", markdown="# 查询运行")
            case.send("report", target=key+"/R1", rev=2, title="证据", markdown="查询报告")
        case.harness.owner("project", project="另一个项目")
        case.send("experiment", project="另一个项目", markdown="# 别处")
        cli("open", f"http://127.0.0.1:{case.harness.port}/#records/E002",
            "--browser=chrome", "--profile=" + profile)
        run("""
        const check=(ok,msg)=>{if(!ok)throw Error(msg)};
        const ids=async()=>page.locator('#list [data-record]').evaluateAll(rows=>rows.map(r=>r.dataset.record).join());
        const button=name=>page.getByRole('button',{name,exact:true});
        const star=page.locator('#detail [data-favorite=E002]');
        await page.locator('#order').selectOption('id-asc');
        await button('标记已阅').click();
        await page.locator('#detail').getByText('已阅',{exact:true}).waitFor();
        const body=await page.locator('#E002-body').elementHandle();
        await star.focus();
        await page.keyboard.press('Space');
        await page.locator('#list [aria-label="取消收藏 E002"]').waitFor();
        check(await star.evaluate(e=>e===document.activeElement),'keyboard focus');
        check(await body.evaluate(e=>e.isConnected),'detail reloaded');
        check(await ids()==='E001,E002,E003','star changed order');
        await page.locator('#list [data-pin=E002]').click();
        await page.locator('#detail [aria-label="取消置顶 E002"]').waitFor();
        check(await ids()==='E002,E001,E003','pin');
        await page.locator('#detail [data-pin=E002]').click();
        await page.locator('#list [aria-label="置顶 E002"]').waitFor();
        check(await ids()==='E001,E002,E003','unpin');
        await button('只看收藏').click();
        check(await ids()==='E002'&&!await button('全部标为已阅').count(),'filter');
        await page.getByText('仅看未阅 0').click();
        await page.locator('#list .empty').waitFor();
        await page.getByText('仅看未阅 0').click();
        await star.click();
        await page.locator('#list .empty').waitFor();
        check(await body.evaluate(e=>e.isConnected),'removed detail');
        await star.click();
        await page.locator('#list [aria-label="取消收藏 E002"]').waitFor();
        for(const text of ['查询运行','查询报告']){
          await page.locator('#query').fill(text);
          check(await ids()==='E002/R1','query '+text+' '+await ids());
        }
        await page.locator('#list .hit').click();
        await page.locator('#detail [aria-label="取消收藏 E002"]').waitFor();
        await page.locator('#project-select').selectOption('另一个项目');
        await page.locator('#list [data-record=E004]').waitFor();
        check(await button('只看收藏').getAttribute('aria-pressed')==='false','project');
        await page.locator('#tabs [data-tab=A]').click();
        check(!await button('只看收藏').count()&&!await page.locator('.favorite').count(),'asset');
        """)
        case.send("edit", target="E002", rev=3, changes=dict(title="更新"))
        cli("goto", f"http://127.0.0.1:{case.harness.port}/#records/E002")
        run("""
        await page.reload();
        await page.setViewportSize({width:390,height:800});
        await page.locator('#list [data-unread] [aria-label="取消收藏 E002"]').waitFor();
        await page.locator('#favorite-filter').click();
        await page.getByText('仅看未阅 1').click();
        await page.locator('#list [data-record=E002]').waitFor();
        await page.locator('#trash-link').click();
        if(await page.locator('#favorite-filter').isVisible()||await page.locator('.favorite').count())
          throw Error('trash');
        """)
        open_offline(cli, (case.storage/"index.html").read_text(encoding="utf8"), "E002")
        run("""
        await page.locator('#E002-body').waitFor();
        if(await page.locator('#favorite-filter,.favorite').count())throw Error('offline');
        """)


if __name__ == "__main__":
    main()
