// One snapshot of the catalog canvas for this page session: leaving Network (another
// tab or network view) and coming back redraws it without another overview request.
// It belongs to the catalog view's overview slice and to the catalog_version reported by
// /api/workspace/meta; an unknown or different version never matches. A reload clears it.
const scope='catalog:overview';
let entry=null;
export function readNetworkSession(version){return version!=null&&version!==''&&entry?.scope===scope&&entry.version===String(version)?entry.value:null;}
export function saveNetworkSession(version,value){entry=version!=null&&version!==''&&value?{scope,version:String(version),value}:null;}
