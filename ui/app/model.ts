import * as T from './vendor/three.module.min.js';

// The supplied OBJ uses named triangle meshes in millimetres with Z up.
// Convert to a Y-up render scene, 20 mm per display unit.
const point=(x:number,y:number,z:number)=>new T.Vector3((x-42)/20,(z-100)/20,(70-y)/20);
export type RigMesh=T.Mesh<T.BufferGeometry,T.MeshStandardMaterial>;
export type Part=T.Group & {children:RigMesh[]};
const names:Record<string,string>={
 MOTOR:'RS-775 motor',COUPLER:'Coupling',SHAFT:'Steel shaft',BEARING_BLOCK:'Bearing housing',
 BEARING_685ZZ_UPPER:'Upper 685ZZ',BEARING_685ZZ_LOWER:'Lower 685ZZ',
 SPINDLE_1:'Spindle cartridge',
 BRASS_LEAF:'Leaf striker',
 BOLT_BB:'Bearing bolts',ICS:'Microphone',MIC:'Microphone',IR:'RPM sensor',STEEL_WAVE:'Waveguide',
 ACCEL:'Accelerometer',BOLT_ACCEL:'Accelerometer',RUBBER:'Isolation feet',BOLT_FOOT:'Isolation feet',
 BASE:'Base plate',STEEL_BALLAST:'Base plate',TOP_SHELF:'Motor shelf',MID_SHELF:'Bearing shelf',
 BRACKET:'Sensor brackets',COL:'Columns',GUSSET:'Gussets'
};
// Display-only base, symmetric about the spindle at X=66 mm. Leave the CAD export intact.
const width=132,depth=140;
function compactPlate(z:number){
 const w=width,h=depth,r=6;
 const outline=new T.Shape();
 outline.moveTo(r,0);outline.lineTo(w-r,0);outline.quadraticCurveTo(w,0,w,r);
 outline.lineTo(w,h-r);outline.quadraticCurveTo(w,h,w-r,h);
 outline.lineTo(r,h);outline.quadraticCurveTo(0,h,0,h-r);
 outline.lineTo(0,r);outline.quadraticCurveTo(0,0,r,0);
 for(const x of [10,w-10])for(const y of [10,h-10]){
  const hole=new T.Path();hole.absarc(x,y,1.6,0,2*Math.PI,true);outline.holes.push(hole);
 }
 const geo=new T.ExtrudeGeometry(outline,{depth:3,bevelEnabled:false});
 const origin=point(0,0,z);
 return geo.rotateX(-Math.PI/2).scale(.05,.05,.05).translate(...origin.toArray());
}
// Average coincident normals only across shallow seams. Keep machined shoulders sharp.
function smoothRounds(geo:T.BufferGeometry){
 const {position:p,normal:n}=geo.attributes;
 const seams=new Map<string,number[]>();
 for(let i=0;i<p.count;i++){
  const key=[p.getX(i),p.getY(i),p.getZ(i)].join(',');
  if(!seams.has(key))seams.set(key,[]);
  seams.get(key)!.push(i);
 }
 const axis=new T.Vector3(),v=new T.Vector3(),sum=new T.Vector3();
 const original=n.clone();
 for(const ids of seams.values())for(const i of ids){
  axis.fromBufferAttribute(original,i);sum.setScalar(0);
  for(const j of ids){
   v.fromBufferAttribute(original,j);
   if(axis.dot(v)>.91)sum.add(v);
  }
  sum.normalize();n.setXYZ(i,sum.x,sum.y,sum.z);
 }
}
export async function build(scene:T.Scene){
 const [obj,mtl]=await Promise.all(['rig.obj','rig.mtl'].map(async url=>{
  const r=await fetch(url);if(!r.ok)throw Error(url);return r.text();
 }));
 const palette:Record<string,T.MeshStandardMaterialParameters>={};let mat:T.MeshStandardMaterialParameters={};
 for(const line of mtl.split(/\r?\n/)){
  const [k,...v]=line.trim().split(/\s+/);
  if(k==='newmtl')mat=palette[v[0]]={};
  if(k==='Kd')mat.color=new T.Color().setRGB(+v[0],+v[1],+v[2],T.SRGBColorSpace);
  if(k==='d')mat.opacity=Number(v[0]);
 }
 type Surface={id:string;tri:number[];material:string};
 const parts:Record<string,Part>={},vertices=[new T.Vector3()],objects:Surface[]=[];
 let current!:Surface;
 for(const line of obj.split(/\r?\n/)){
  const [k,...v]=line.trim().split(/\s+/);
  if(k==='v')vertices.push(point(+v[0],+v[1],+v[2]));
  if(k==='o'){current={id:v[0],tri:[],material:""};objects.push(current)}
  if(k==='usemtl')current.material=v[0];
  if(k==='f')for(const index of v)current.tri.push(...vertices[Number(index)].toArray());
 }
 for(const {id,tri,material} of objects){
  // Open-sided dashboard view. Retain the upright flanges, shelves and braces.
  if(/^IR_RPM_|^BRACKET_IR/.test(id))continue;
  if(material==='acrylic_clear'||/^(GUARD_|COL_WEB_|REAR_SHEAR)/.test(id))continue;
  if(/^(KERF_COUPON|SPINDLE_[234]|ICS|MIC|SPINDLE_TRAY|ESP32_|PWM_|STANDOFF_)/.test(id))continue;
  const name=names[Object.keys(names).find(k=>id.startsWith(k))??""]||id;
  if(!parts[name]){
   const group=new T.Group() as Part;group.name=name;parts[name]=group;scene.add(group);
  }
  const geo=id.startsWith('BASE_')?compactPlate(id==='BASE_TOP'?-3:-6):
    new T.BufferGeometry().setAttribute('position',new T.Float32BufferAttribute(tri,3));
  if(/^(RUBBER|BOLT)_FOOT_[24]$/.test(id))geo.translate((width-210)/20,0,0);
  geo.computeVertexNormals();
  const metal=['steel','motor_silver','aluminum','brass'].includes(material);
  const style=palette[material],glass=material.startsWith('acrylic');
  if(!glass)smoothRounds(geo);
  const finishes:Record<string,[number,number,number]>={
   acrylic_smoked:[0x36404b,.17,.32],motor_silver:[0xc7cdd1,.84,.32],
   aluminum:[0xd3d7db,.74,.27],steel:[0xabb6bf,.89,.22],brass:[0xd5a455,.8,.29],
   rubber_black:[0x191c20,.02,.8],pcb_blue:[0x19435b,.18,.39],
   petg_grey:[0x555e68,.08,.5],spindle_green:[0x34786c,.24,.37]
  };
  const [color,metalness,roughness]=finishes[material]??[style.color,metal?.82:.09,.43];
  geo.computeBoundingBox();
  const m=new T.MeshStandardMaterial({...style,color:id.startsWith("COUPLER")?0x202327:color,opacity:1,side:T.DoubleSide,metalness,roughness});
  m.userData={original:m.color.clone(),opacity:m.opacity,glass};
  const mesh=new T.Mesh(geo,m);mesh.name=id;mesh.castShadow=mesh.receiveShadow=true;
  parts[name].add(mesh);
  if(glass){
   const edges=new T.LineSegments(new T.EdgesGeometry(geo,30),new T.LineBasicMaterial({
    color:0xc6d4df,transparent:true,opacity:.12}));
   mesh.add(edges);
  }
 }
 // Reflective module on the right of the coupling, one white index strip.
 const sensor=new T.Group() as Part;
 sensor.name='RPM sensor';parts[sensor.name]=sensor;scene.add(sensor);
 function component(geo:T.BufferGeometry,x:number,y:number,z:number,color:number){
  const m=new T.MeshStandardMaterial({color,roughness:.43});
  m.userData={original:m.color.clone(),opacity:1};
  const mesh=new T.Mesh(geo.translate(...point(x,y,z).toArray()),m);
  mesh.castShadow=mesh.receiveShadow=true;sensor.add(mesh);return m;
 }
 component(new T.BoxGeometry(1.12,.55,.08),95,72,121,0x124a62);
 component(new T.BoxGeometry(.27,.24,.16),95,69.6,121,0x137dcc);
 component(new T.BoxGeometry(.23,.12,.06),89,70.6,121,0x17191d);
 for(const h of [118.6,123.4]){
  const c=h>120?0x111318:0xe5eff3;
  component(new T.CylinderGeometry(.098,.098,.32,24).rotateZ(Math.PI/2),81.8,72,h,c);
  component(new T.SphereGeometry(.098,20,12),78.6,72,h,c);
 }
 const lamp=component(new T.BoxGeometry(.14,.08,.045),102,70.75,118.4,0x184831);
 component(new T.BoxGeometry(.14,.08,.045),102,70.75,123.6,0x438f52);
 const wheel=parts['Spindle cartridge'];
 for(const g of Object.values(parts)){
  const center=g===wheel?point(66,72,39):new T.Box3().setFromObject(g).getCenter(new T.Vector3());
  g.position.copy(center);
  for(const mesh of g.children)mesh.position.sub(center);
 }
 const shaft=parts['Steel shaft'],coupling=parts.Coupling;
 // Thin index marks make axial rotation legible on the circular CAD surfaces.
 function marker(g:Part,x:number,y:number,z:number,w:number,h:number,d:number){
  const m=new T.MeshStandardMaterial({color:0xffffff,roughness:.5});
  m.userData={original:m.color.clone(),opacity:1};
  const mesh=new T.Mesh(new T.BoxGeometry(w,h,d),m);mesh.position.set(x,y,z);g.add(mesh);
 }
 const tape=new T.CylinderGeometry(.481,.481,.56,48,1,true,-.23,.46);
 const strip=new T.MeshStandardMaterial({color:0xfffdf5,side:T.DoubleSide});
 strip.userData={original:strip.color.clone(),opacity:1};
 const mark=new T.Mesh(tape,strip);mark.position.y=-.31;coupling.add(mark);
 marker(wheel,0,.21,.751,.086,.34,.009);
 return {parts,wheel,shaft,coupling,lamp,
  spin(angle:number){shaft.rotation.y=coupling.rotation.y=wheel.rotation.y=angle}
 };
}
