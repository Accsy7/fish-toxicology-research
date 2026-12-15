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
window.CatalogWorkbench={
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
