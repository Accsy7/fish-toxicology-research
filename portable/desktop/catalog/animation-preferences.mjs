// Store only explicit animation choices for this app, never graph or source data.
// A later system preference change takes precedence over an older app choice.
const key='fish-toxicology:catalog-network:animations:v1';
export function readAnimationPreferences(reduced,storage){
 try{
  const value=JSON.parse((storage||window.localStorage).getItem(key)||'null');
  if(!value||value.reduced!==Boolean(reduced))return {};
  return Object.fromEntries(['motion','smooth'].filter(name=>typeof value[name]==='boolean').map(name=>[name,value[name]]));
 }catch{return {};}
}
export function saveAnimationPreference(name,on,reduced,storage){
 if(!['motion','smooth'].includes(name))return;
 try{(storage||window.localStorage).setItem(key,JSON.stringify({...readAnimationPreferences(reduced,storage),reduced:Boolean(reduced),[name]:Boolean(on)}));}catch{}
}
export function clearAnimationPreferences(storage){
 try{(storage||window.localStorage).removeItem(key);}catch{}
}
