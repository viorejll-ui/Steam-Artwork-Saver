import React, {useState,useEffect,useRef} from "react";
import {ButtonItem, PanelSection, PanelSectionRow, DropdownItem, findSP, Focusable, GamepadButton} from "@decky/ui";
import {callable, definePlugin, toaster} from "@decky/api";
import {HotkeyService} from "./service";
import {LABELS, Shortcut, SCREEN_LABELS, ScreenShortcut} from "./hotkey";
import {Candidate} from "./scanner";
import {findArtwork} from "./finder";


function Content({service}:{service:HotkeyService}) {
  const [,refresh]=useState(0);
  useEffect(()=>service.subscribe(()=>refresh(n=>n+1)),[service]);
  const [selected,setSelected]=useState<Candidate|null>(null);
  const [searching,setSearching]=useState(false);
  const [finding,setFinding]=useState("Открой большую иллюстрацию Steam, затем найди её.");
  const lastPress=useRef(0);
  async function search(){
    if(searching||service.busy)return;
    setSearching(true);setSelected(null);setFinding("Поиск...");
    try {
      const {selected:art,detail}=await findArtwork();
      if(!art){setFinding("Большая картинка не определена. Открой её полностью и повтори поиск.\n"+detail);return;}
      setSelected(art);setFinding("Найдена большая картинка.\n"+detail);
    }catch(e){setFinding("Ошибка поиска: "+String(e));}
    finally{setSearching(false);}
  }
  function save() {
    const now=Date.now();
    if(!selected||service.busy||now-lastPress.current<500)return;
    lastPress.current=now;
    void service.saveSelected(selected);
  }
  return <div data-artwork-saver="true">
    <PanelSection title="Горячая клавиша">
      <PanelSectionRow><DropdownItem label="Комбинация" rgOptions={[
        {data:"triple_l5",label:"L5 × 3 (тройное нажатие)"},
        {data:"double_l5",label:"L5 × 2 (двойное нажатие)"},
        {data:"steam_r4",label:"STEAM + R4"},
        {data:"rear",label:"L5 + R5 (нижние задние кнопки)"},
        {data:"sticks",label:"L3 + R3 (нажатие стиков)"},
        {data:"off",label:"Выключено"}]} selectedOption={service.choice} onChange={(option)=>service.select(option.data as Shortcut)} /></PanelSectionRow>
      <PanelSectionRow><div style={{fontSize:13,whiteSpace:"pre-wrap",overflowWrap:"anywhere"}}>
        {service.choice!=="off"&&<div style={{fontWeight:600,marginBottom:6}}>Открой скриншот или иллюстрацию Steam, закрой Decky и {service.choice==="triple_l5"?<>быстро нажми L5 три раза, не удерживая кнопку.</>:service.choice==="double_l5"?<>быстро нажми L5 два раза, не удерживая кнопку.</>:service.choice==="steam_r4"?<>удерживай STEAM, нажми R4 на 0,2 секунды и отпусти обе кнопки.</>:<>удерживай {LABELS[service.choice]} полсекунды.</>}</div>}
        {service.inputStatus}
      </div></PanelSectionRow>
      <PanelSectionRow><div style={{fontSize:12,whiteSpace:"pre-wrap",overflowWrap:"anywhere",opacity:0.85}}>
        Комбинация работает только в разделе изображений Steam. В других разделах и при запущенной игре сохранение выключено.
      </div></PanelSectionRow>
      <PanelSectionRow><div style={{fontSize:13,whiteSpace:"pre-wrap",overflowWrap:"anywhere"}}>{service.status}</div></PanelSectionRow>
      <PanelSectionRow><div style={{fontSize:12,opacity:0.8,overflowWrap:"anywhere"}}>{service.contextDiagnostic}</div></PanelSectionRow>
      {service.searchDiagnostic&&<PanelSectionRow><div style={{fontSize:12,opacity:0.8,overflowWrap:"anywhere"}}>Поиск: {service.searchDiagnostic}</div></PanelSectionRow>}
    </PanelSection>
    <PanelSection title="Сохранение">
      <PanelSectionRow><ButtonItem disabled={searching||service.busy} onClick={()=>void search()}>Найти большую фотографию</ButtonItem></PanelSectionRow>
      <PanelSectionRow><div style={{fontSize:13}}>{finding}</div></PanelSectionRow>
      {selected&&<>
        <PanelSectionRow><Focusable role="button" tabIndex={0} aria-disabled={service.busy}
          onClick={save} onActivate={save} onOKButton={save}
          onButtonDown={(event)=>{if(event.detail.button===GamepadButton.OK)save();}}
          style={{padding:"14px 12px",background:service.busy?"#364451":"#1d6b92",borderRadius:6,fontWeight:700,textAlign:"center"}}>
          {service.busy?"Скачивание…":"Скачать большую фотографию"}
        </Focusable></PanelSectionRow>
        <PanelSectionRow><div>
          <img src={selected.preview} alt="Иллюстрация Steam" style={{width:"100%",maxHeight:180,objectFit:"contain",background:"#10151d",borderRadius:6}} />
          {selected.title&&<div>{selected.title}</div>}
          {selected.width>0&&<div style={{fontSize:12,opacity:0.75}}>{selected.width} × {selected.height} (предпросмотр)</div>}
        </div></PanelSectionRow>
      </>}
      <PanelSectionRow><div style={{fontSize:13,whiteSpace:"pre-wrap",overflowWrap:"anywhere"}}>{service.status}</div></PanelSectionRow>
    </PanelSection>
    <PanelSection title="Скриншот экрана">
      <PanelSectionRow><DropdownItem label="Комбинация" rgOptions={[
        {data:"triple_r5",label:"R5 × 3 (тройное нажатие)"},
        {data:"double_r5",label:"R5 × 2 (двойное нажатие)"},
        {data:"steam_l4",label:SCREEN_LABELS.steam_l4},
        {data:"screen",label:SCREEN_LABELS.screen},
        {data:"off",label:SCREEN_LABELS.off}]} selectedOption={service.screenChoice} onChange={(option)=>service.selectScreen(option.data as ScreenShortcut)} /></PanelSectionRow>
      <PanelSectionRow><div style={{fontSize:13,whiteSpace:"pre-wrap",overflowWrap:"anywhere"}}>{service.screenChoice==="triple_r5"?"Быстро нажми R5 три раза, не удерживая кнопку.":service.screenChoice==="double_r5"?"Быстро нажми R5 два раза, не удерживая кнопку.":service.screenChoice==="steam_l4"?"Удерживай STEAM, нажми L4 на 0,2 секунды и отпусти обе кнопки.":service.screenChoice==="screen"?"Удерживай L4 + R4 полсекунды.":""}{"\n"}{service.screenInput}</div></PanelSectionRow>
      <PanelSectionRow><ButtonItem disabled={service.screenBusy} onClick={()=>void service.manualScreen()}>{service.screenBusy?"Ожидание…":"Сделать скриншот"}</ButtonItem></PanelSectionRow>
      <PanelSectionRow><div style={{fontSize:13,whiteSpace:"pre-wrap",overflowWrap:"anywhere"}}>{service.screenStatus}{"\n"}/home/deck/Pictures/Steam Screenshots</div></PanelSectionRow>
    </PanelSection>
    <PanelSection title="Папки">
      <PanelSectionRow><div style={{fontSize:13,whiteSpace:"pre-wrap",overflowWrap:"anywhere"}}>{service.folderStatus}</div></PanelSectionRow>
      <PanelSectionRow><ButtonItem onClick={()=>void service.checkFolder(true)}>Проверить обе папки</ButtonItem></PanelSectionRow>
    </PanelSection>
  </div>;
}
// Single-colour Steam-style picture glyph; inherits the menu's foreground.
function PictureIcon({size=20}:{size?:number}) {
  return <svg aria-hidden="true" width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
    <rect x="3" y="4" width="18" height="16" rx="2"/>
    <path d="m3 16 6-6 4 4 3-3 5 5"/>
    <circle cx="16.5" cy="8" r="1" fill="currentColor" stroke="none"/>
  </svg>;
}

export default definePlugin(()=>{
  const service=new HotkeyService();
  return {name:"Steam Artwork Saver",titleView:<div style={{display:"flex",alignItems:"center",gap:8}}><PictureIcon size={18}/><span>Steam Artwork Saver</span></div>,content:<Content service={service}/>,icon:<PictureIcon/>,onDismount(){service.stop();}};
});
