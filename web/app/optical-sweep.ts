// One pixel grid for the modeled plate, its optical reflections and the surrounding bench.
const inks = [
  "#10292d","#142f33","#19373a","#1e3d3f","#254749","#2c5050","#395d59",
  "#456b60","#577b6c","#728b77","#91a18b","#acb59c","#c5c6a9","#e2dbc0","#fff1d2",
  "#554b3c","#756044","#93754b","#bd8b51","#d99b59","#f1b56c","#ffd393","#ffdfad",
].map(hex => [1,3,5].map(i => parseInt(hex.slice(i,i+2),16)))
const matrix = [0,8,2,10,12,4,14,6,3,11,1,9,15,7,13,5]
const clamp = (n:number) => Math.max(0,Math.min(1,n))
const nearest = new Uint8Array(32*32*32)
for(let r=0;r<32;r++) for(let g=0;g<32;g++) for(let b=0;b<32;b++) {
  let closest=0, distance=Infinity
  inks.forEach(([ir,ig,ib],i) => {
    const score=.30*(r*255/31-ir)**2+.53*(g*255/31-ig)**2+.17*(b*255/31-ib)**2
    if(score<distance){closest=i;distance=score}
  })
  nearest[r*1024+g*32+b]=closest
}
const channel=(value:number)=>Math.round(clamp(value/255)*31)

export function startSweep(host:HTMLElement, source:HTMLImageElement, reduced:MediaQueryList) {
  const canvas=document.createElement("canvas")
  const ctx=canvas.getContext("2d",{alpha:false})
  if(!ctx)return
  let base:ImageData | undefined
  let glints: {x:number;y:number}[]=[]
  let raf=0, previousStep=-1
  const born=performance.now()

  function draw() {
    raf=0
    if(!base)return
    const age=performance.now()-born
    const intro=reduced.matches ? 1 : Math.min(1,age/1800)
    const scroll=reduced.matches ? 0 : clamp(-host.getBoundingClientRect().top/Math.max(1,host.clientHeight))
    const step=Math.round((intro*.72+scroll*.28)*64)
    if(step!==previousStep) {
      previousStep=step
      ctx!.putImageData(base,0,0)
      for(const {x,y} of glints) {
        const distance=Math.abs(x/canvas.width - (.32+.74*step/64) + .11*y/canvas.height)
        if(distance>.055)continue
        ctx!.fillStyle=distance<.018 ? "#fff0cb" : "#f1b56c"
        ctx!.fillRect(x,y,1,1)
        if(distance<.012){ctx!.fillRect(x-1,y,3,1);ctx!.fillRect(x,y-1,1,3)}
      }
    }
    if(intro<1)raf=requestAnimationFrame(draw)
  }
  function queueDraw(){if(!raf)raf=requestAnimationFrame(draw)}

  function paint() {
    if(!source.complete || !source.naturalWidth || !host.clientWidth || !host.clientHeight)return
    const mobile=host.clientWidth<=760
    const pixel=mobile ? 2 : 3
    const width=Math.max(1,Math.ceil(host.clientWidth/pixel)),height=Math.max(1,Math.ceil(host.clientHeight/pixel))
    canvas.width=width;canvas.height=height
    const maxW=width*(mobile ? .96 : .55)
    const maxH=mobile ? Math.min(height*.57,width*.66) : height*.84
    const scale=Math.min(maxW/source.naturalWidth,maxH/source.naturalHeight)
    const w=source.naturalWidth*scale, h=source.naturalHeight*scale
    const left=mobile ? (width-w)/2 : width*.707-w/2
    const top=mobile ? height-h-22/pixel : (height-h)/2
    // Draw the bench under transparent molded walls. The plate always uses contain framing.
    const desk=ctx!.createImageData(width,height)
    for(let y=0;y<height;y++) for(let x=0;x<width;x++) {
      const i=4*(y*width+x)
      const u=(x-left)/w,v=(y-top)/h
      const pool=Math.exp(-((u-.59)**2*4+(v-.75)**2*5))
      const glimmer=Math.exp(-((u-.67)**2*26+(v-.86)**2*100))
      const line=(x%18===0 || y%18===0) ? 1 : 0
      desk.data[i]=17+pool*16+glimmer*35+line
      desk.data[i+1]=42+pool*13+glimmer*8+line
      desk.data[i+2]=47+pool*10+line
      desk.data[i+3]=255
    }
    ctx!.putImageData(desk,0,0)
    ctx!.imageSmoothingEnabled=true
    ctx!.drawImage(source,left,top,w,h)
    const frame=ctx!.getImageData(0,0,width,height), bytes=frame.data
    glints=[]
    for(let y=0;y<height;y++)for(let x=0;x<width;x++){
      const i=4*(y*width+x)
      const tint=(matrix[(y%4)*4+x%4]/16-.5)*8
      const rr=channel(bytes[i]+tint)
      const gg=channel(bytes[i+1]+tint)
      const bb=channel(bytes[i+2]+tint)
      const ink=inks[nearest[rr*1024+gg*32+bb]]
      if(bytes[i]>185 && bytes[i+1]>130 && (x*37 + y*83)%173===0) glints.push({x,y})
      bytes[i]=ink[0];bytes[i+1]=ink[1];bytes[i+2]=ink[2]
    }
    base=frame
    previousStep=-1
    if(!canvas.parentNode) host.appendChild(canvas)
    queueDraw()
  }
  const resize=new ResizeObserver(paint)
  resize.observe(host)
  source.addEventListener("load",paint)
  window.addEventListener("scroll",queueDraw,{passive:true})
  reduced.addEventListener("change",paint)
  paint()
  return () => {
    resize.disconnect()
    source.removeEventListener("load",paint)
    window.removeEventListener("scroll",queueDraw)
    reduced.removeEventListener("change",paint)
    cancelAnimationFrame(raf)
    canvas.remove()
  }
}
