// Render the hero's optical illustration from a new orthographic plate model.
// Run from web with node scripts/render-intro-plate.mjs.
import sharp from "sharp"
import {fileURLToPath} from "node:url"

const width=127.76, depth=85.48, height=14.4, pitch=9
const radians=degrees=>degrees*Math.PI/180
const az=radians(11), el=radians(45)
const scale=6.9, ox=515, oy=368
function project(x,y,z) {
  return [ox+scale*(x*Math.cos(az)-y*Math.sin(az)),
    oy+scale*(Math.sin(el)*(x*Math.sin(az)+y*Math.cos(az))-z*Math.cos(el))]
}
const xy=(x,y,z)=>project(x,y,z).map(n=>n.toFixed(2)).join(",")
function path(points,z) { return "M"+points.map(([x,y])=>xy(x,y,z)).join(" L")+" Z" }
function arc(cx,cy,r,start,end,steps=24){
  return Array.from({length:steps+1},(_,i)=>{
    const a=radians(start+(end-start)*i/steps)
    return [cx+r*Math.cos(a),cy+r*Math.sin(a)]
  })
}
function rounded(inset=0,r=2.7){
  const x=width/2-inset,y=depth/2-inset
  return [...arc(x-r,y-r,r,0,90,8),...arc(-x+r,y-r,r,90,180,8),
    ...arc(-x+r,-y+r,r,180,270,8),...arc(x-r,-y+r,r,270,360,8)]
}
const face=(shape,fill,stroke="none",sw=1)=>'<path d="'+shape+'" fill="'+fill+'" stroke="'+stroke+'" stroke-width="'+sw+'"/>'
const line=(coords,color,sw=1)=>'<path d="M'+coords.map(p=>xy(...p)).join(" L")+'" fill="none" stroke="'+color+'" stroke-width="'+sw+'" stroke-linecap="round"/>'
const wall=(a,b,z1,z2)=>"M"+[xy(...a,z2),xy(...b,z2),xy(...b,z1),xy(...a,z1)].join(" L")+" Z"
const defs=`<defs>
 <linearGradient id="glass" x2=".95" y2="1" gradientUnits="objectBoundingBox"><stop stop-color="#93bcb1"/><stop offset=".18" stop-color="#5a8b86"/><stop offset=".48" stop-color="#9cb1a1"/><stop offset=".60" stop-color="#486e6d"/><stop offset=".72" stop-color="#b6a883"/><stop offset=".76" stop-color="#deb282"/><stop offset="1" stop-color="#5a837c"/></linearGradient>
 <linearGradient id="well" x1="0" y1="0" x2=".65" y2="1"><stop stop-color="#101f25"/><stop offset=".34" stop-color="#1b373b"/><stop offset=".67" stop-color="#345a59"/><stop offset=".86" stop-color="#638579"/><stop offset="1" stop-color="#c1b99a"/></linearGradient>
 <linearGradient id="amber" x1=".2" y1="0" x2=".8" y2="1"><stop stop-color="#2a3535"/><stop offset=".45" stop-color="#524738"/><stop offset=".72" stop-color="#776347"/><stop offset=".91" stop-color="#b88e66"/><stop offset="1" stop-color="#eac197"/></linearGradient>
 <linearGradient id="front" x1="0" y1="0" x2="1" y2=".6"><stop stop-color="#8ba79b" stop-opacity=".8"/><stop offset=".13" stop-color="#2b4e50" stop-opacity=".84"/><stop offset=".5" stop-color="#496661" stop-opacity=".88"/><stop offset=".7" stop-color="#ad8e62" stop-opacity=".85"/><stop offset=".82" stop-color="#355a59"/><stop offset="1" stop-color="#728d7c"/></linearGradient>
 <linearGradient id="end" x1="0" y1="0" x2="1" y2="1"><stop stop-color="#253f43"/><stop offset=".42" stop-color="#526d63"/><stop offset=".68" stop-color="#a18b64"/><stop offset="1" stop-color="#2b4849"/></linearGradient>
 <linearGradient id="lip"><stop stop-color="#7c9990"/><stop offset=".25" stop-color="#d1d2b2"/><stop offset=".57" stop-color="#8ca799"/><stop offset=".74" stop-color="#ffce91"/><stop offset=".86" stop-color="#adc4ae"/><stop offset="1" stop-color="#78988d"/></linearGradient>
 <filter id="shadow" x="-.3" y="-.4" width="1.6" height="1.8"><feGaussianBlur stdDeviation="9"/></filter>
 </defs>`
const plate=[]
const floor=rounded()
plate.push('<g opacity=".7" filter="url(#shadow)" transform="translate(-10,16)">'+face(path(floor,0),"#071c20")+'</g>')
// Short copper caustics transmitted by the molded front and right walls.
for(let i=0;i<19;i++){
 const x=-58+i*6.2
 const ends=[[x-1,depth/2+1],[x+1,depth/2+1],[x+4.0,depth/2+4+2*(i%3)],[x+2.7,depth/2+3.4+2*(i%3)]]
 plate.push('<g opacity="'+(.06+.13*(.5+.5*Math.cos(i*.81)))+'">'+face(path(ends,0),"#f3b675")+'</g>')
}
plate.push('<g opacity=".60">'+face(path(floor,.8),"#294c4c","#77928b",2)+'</g>')
const front=depth/2,right=width/2
plate.push(face(wall([-right+2,front],[right-2,front],1.3,height),"url(#front)"))
plate.push(face(wall([right,front-2],[right,-front+2],1.3,height),"url(#end)"))
for(const [cx,cy,a] of [[right-2.7,front-2.7,0],[-right+2.7,front-2.7,90],[right-2.7,-front+2.7,270]]){
 const pts=arc(cx,cy,2.7,a,a+90,8)
 for(let i=0;i<8;i++) plate.push(face(wall(pts[i],pts[i+1],1,height),"url(#front)"))
}
// The front skirt reveals the floor of each first-row cup behind the outer plastic.
for(let col=0;col<12;col++){
 const x=(col-5.5)*pitch
 const cup=arc(x,3.5*pitch,3.15,-180,0,14)
 plate.push('<g opacity=".44">'+face(path(cup,2.1),"#4c7471")+
   line([[x-2.95,front-1,12],[x-2.55,front-1,4.2],[x-1.6,front-1,3.1],[x+1.6,front-1,3.1],[x+2.55,front-1,4.2],[x+2.95,front-1,12]],"#c0c6b5",2.4)+'</g>')
}
// Interior polymer ribs are visible through the clear skirt.
for(let c=0;c<12;c++){
 const x=(c-5.5)*pitch
 plate.push(line([[x-3,front,12.6],[x-3,front,4.7],[x-2.1,front,3.8],[x+2,front,3.8],[x+2.8,front,4.5],[x+2.8,front,12.6]],"#6a8275",2))
 plate.push(line([[x-2.6,front,11.9],[x-2.6,front,4.7]], c%5===3?"#d39e65":"#a5b2a1",1.3))
}
for(let r=0;r<8;r++) {
 const y=(r-3.5)*pitch
 plate.push(line([[right,y-3,11.5],[right,y-3,4],[right,y+2,4],[right,y+2,11.5]],"#72877a",1.8))
}
for(const [z,color,sw] of [[1.1,"#b8bfaa",3.3],[2.5,"#5b756e",2],[3.3,"#a4a798",1.3]])
 plate.push(line([[-right+2,front,z],[right-2,front,z],[right,front-2,z],[right,-front+2,z]],color,sw))
plate.push('<g opacity=".77">'+face(path(floor,height),"url(#glass)","url(#lip)",4)+'</g>')
// Faint lower rings can be seen through the clear top between the open wells.
for(let r=0;r<8;r++)for(let c=0;c<12;c++){
 const x=(c-5.5)*pitch,y=(r-3.5)*pitch
 const rim=arc(x,y,3.27,-18,134,16)
 plate.push('<g opacity=".33">'+line(rim.map(([u,v])=>[u,v,height-2.8]),"#bdd0bd",1.3)+
   line([[x+2.75,y+1.6,height-.3],[x+2.75,y+1.6,height-2.8]],"#92b0a7",1.1)+'</g>')
}
plate.push(face(path(rounded(1.7),height),"none","#b0bca7",1.4))
for(let row=0;row<8;row++)for(let col=0;col<12;col++){
 const x=(col-5.5)*pitch,y=(row-3.5)*pitch
 const ring=(radius)=>path(arc(x,y,radius,0,360,36),height)
 const glint=(start,end,color,sw,r)=>'<path d="M'+arc(x,y,r,start,end,12).map(([a,b])=>xy(a,b,height)).join(" L")+'" fill="none" stroke="'+color+'" stroke-width="'+sw+'"/>'
 const copper=Math.abs(col*.75+row*.43-8.2)<1.02
 plate.push(face(ring(3.77),"#60776f"),face(ring(3.4),copper?"url(#amber)":"url(#well)"),
  glint(156,305,copper?"#e8c89c":"#d4d8c3",2.5,3.51),glint(-48,111,copper?"#f5c590":"#96afa3",1.6,3.43),
  glint(12,104,copper?"#d0a774":"#6c9389",1.2,2.68))
}
const svg='<svg xmlns="http://www.w3.org/2000/svg" width="1030" height="715" viewBox="0 0 1030 715">'+defs+plate.join("")+'</svg>'
const output=fileURLToPath(new URL("../public/landing/microplate-three-quarter.webp",import.meta.url))
await sharp(Buffer.from(svg)).trim({background:"#00000000",threshold:2}).extend({top:20,right:20,bottom:20,left:20,background:"#00000000"}).webp({quality:93,alphaQuality:100}).toFile(output)
