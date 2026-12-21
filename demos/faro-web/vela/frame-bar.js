import {useEffect, useState} from "react";
import {createPortal} from "react-dom";
import {shell} from "virtual:vela-shell";

export function FrameBar({frame,placed,selected,children}) {
  const [hasTitle,setHasTitle] = useState(false);
  useEffect(() => {
    const element = frame.current;
    if (!element) return;
    const update = () => setHasTitle(Boolean(element.querySelector("iframe[data-app-title-row]")));
    const observer = new MutationObserver(update);
    observer.observe(element,{childList:true,subtree:true,attributes:true,attributeFilter:["data-app-title-row"]});
    update();
    return () => observer.disconnect();
  },[frame]);
  const slot = document.getElementById("vela-window-controls");
  const mode = shell.chrome(placed,hasTitle,selected);
  if (!slot || mode === 0) return children;
  return mode === 2 ? createPortal(children,slot) : null;
}
