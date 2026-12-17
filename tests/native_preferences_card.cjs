const {chromium} = require("playwright");
const assert = require("node:assert/strict");
const path = require("node:path");
(async () => {
  const browser = await chromium.launch({args: ["--no-sandbox"]});
  try {
    const fixture = require("./fixtures/card_states_427.json");
    const entity = "sensor.daikin_cycle_ml_cycle_state";
    for (const language of ["en", "nl", "fr"]) {
      const page = await browser.newPage({viewport:{width:350,height:760}});
      page.setDefaultTimeout(5000);
      await page.addScriptTag({path:path.join(__dirname,
        "../custom_components/daikin_cycle_ml/frontend/dcm-native-commission.js")});
      await page.evaluate(({fixture,entity,language}) => {
        const card = document.body.appendChild(document.createElement("dcm-native-preferences"));
        card.setConfig({entity});
        window.calls = [];
        const ha = {...fixture,language,user:{id:"a",is_admin:true},async callWS(msg) {
          window.calls.push(msg);
          if (msg.action === "undo_profile") throw Error("stale_preferences");
          const saved = msg.action === "save_profile";
          const mode = saved ? "advise" : "off";
          return {ownership:"unclaimed",revision:saved ? 2 : 1,profiles:{room_temp_climate_start_stop:{
            eligibility:saved?"verified_settings":"available",source:"native",effective:mode,mode,scope:"original",undo:saved,
            fields:{setpoint:{grid:[15,26,.5],choices:[],unit:"°C"},
              house_settings:{group:"boolean",choices:[]},setpoint_unit:{choices:["auto","celsius"]}},
            values:msg.values||{setpoint:21,house_settings:false,setpoint_unit:"auto"}}},
            review:saved ? {coordination:{decisions:{room_temp_climate_start_stop:"consider_start"},
              priority:"room_temp_climate_start_stop"}} : {}};
        }};
        card.hass = {...ha,user:{id:"b"}};
        window.signIn = () => {card.hass = ha;};
      }, {fixture,entity,language});
      assert.equal(await page.locator("form").count(),0);
      await page.evaluate(() => window.signIn());
      await page.locator('[aria-label="Mode"]').selectOption("advise");
      await page.locator('input[type="number"]').fill("21.5");
      await page.locator("form button").first().click();
      await page.getByText(/consider start/).waitFor();
      await page.getByText(/Settings verified|Instellingen gecontroleerd|Réglages vérifiés/).waitFor();
      await page.getByText(/No native owner|Geen eigen bediening|Commande native inactive/).waitFor();
      assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
      if (language === "en" && process.env.SCREENSHOT) await page.screenshot({path:process.env.SCREENSHOT});
      await page.locator("form button").last().click();
      await page.getByText("stale preferences").waitFor();
      const calls = await page.evaluate(() => window.calls);
      assert.deepEqual(calls.map(c=>c.action),["read_profiles","save_profile","undo_profile"]);
      assert(calls.every(c => c.entry_id === fixture.states[entity].attributes.configured_entry_id));
      assert.equal(calls[1].values.setpoint,21.5);
      assert.equal(calls[1].values.house_settings,false);
      assert.equal(calls[2].revision,2);
      await page.close();
      console.log(language,"passed");
    }
  } finally { await browser.close(); }
})().catch(err=>{console.error(err); process.exitCode = 1;});
