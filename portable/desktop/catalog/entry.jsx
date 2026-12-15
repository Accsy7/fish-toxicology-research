import {ScopedNetwork} from "./scoped/ScopedNetwork.jsx";
import {mountNaturalNetwork} from "./observation/controller.js";
import {naturalNetworkTemplate} from "./observation/template.js";
import React from "react";
import {createRoot} from "react-dom/client";
import {CatalogNetwork} from "./CatalogNetwork.jsx";
import {saveNetworkSession} from "./catalog-session.mjs";

class CanvasBoundary extends React.Component {
  state = {failed:false};
  static getDerivedStateFromError() { return {failed:true}; }
  render(){
    if(!this.state.failed)return this.props.children;
    return <section className="catalog-empty" role="alert">
      <h2>未能打开资料画布</h2>
      <p>请重新载入画布，或直接按表查看来源关系。</p>
      <button onClick={this.props.retry}>重新载入</button>
      <button onClick={this.props.onTables}>按表查看关系</button>
    </section>
  }
}
function mountReader(element,className,content){
  const shadow=element.attachShadow({mode:"open"});
  const styles=document.createElement("link"),host=document.createElement("div");
  styles.rel="stylesheet";styles.href="/readers.css";
  host.className="reader-root";
  shadow.append(styles,host);
  const root=createRoot(host);
  const render=()=>root.render(<div className={"workspace "+className} data-dashboard-layout="viewport">{content}</div>);
  styles.addEventListener("load",render,{once:true});
  const fail=()=>{host.textContent="界面样式未能加载。请重新进入此页面或核对安装文件。"};
  styles.addEventListener("error",fail,{once:true});
  return ()=>{styles.removeEventListener("load",render);styles.removeEventListener("error",fail);root.unmount()}
}
window.CatalogWorkbench={
  scoped(element,props){
    return mountReader(element,"workspace-network-frame",<CanvasBoundary retry={props.retry} onTables={props.onAdvanced}>
      <ScopedNetwork {...props}/>
    </CanvasBoundary>);
  },
  clear(){saveNetworkSession(null)},
  observations(element,props){
    element.innerHTML=naturalNetworkTemplate;
    const viewer=mountNaturalNetwork(element,props);
    return ()=>viewer.dispose()
  },
  mount(element,props){
    const root=createRoot(element);
    let sequence=0;
    const draw=()=>root.render(<CanvasBoundary key={++sequence} retry={()=>{saveNetworkSession(null);draw()}} onTables={props.onTables}>
      <CatalogNetwork {...props}/>
    </CanvasBoundary>);
    draw();
    return ()=>root.unmount()
  }
};
