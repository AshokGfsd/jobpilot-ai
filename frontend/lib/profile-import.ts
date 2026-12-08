import type {Values} from "./domain";

const structured:Record<string,string[]> = {
  experience:["title","company","start_date"],internships:["title","company","start_date"],
  projects:["name"],education:["institution","degree","start_date"],
  certifications:["name","issuer","start_date","date"],achievements:["name"],
};
const empty=(v:unknown)=>v===undefined||v===null||v===""||(Array.isArray(v)&&!v.length);
const object=(v:unknown):v is Values=>!!v&&typeof v==="object"&&!Array.isArray(v);
const normalized=(v:unknown)=>typeof v==="string"?v.trim().replace(/\s+/g," ").toLowerCase():"";
function mergeStrings(old:unknown,fresh:unknown[]):unknown[]{
  const values=Array.isArray(old)?[...old]:[];
  const seen=new Set(values.filter(x=>typeof x==="string").map(normalized));
  for(const value of fresh){
    if(typeof value!=="string")continue;
    const key=normalized(value);
    if(key&&!seen.has(key)){values.push(value.trim());seen.add(key);}
  }
  return values;
}
function sameRecord(a:Values,b:Values,keys:string[]){
  const primary=keys[0];
  if(!normalized(a[primary])||normalized(a[primary])!==normalized(b[primary]))return false;
  return keys.slice(1).every(k=>!normalized(a[k])||!normalized(b[k])||normalized(a[k])===normalized(b[k]));
}
function mergeRecords(old:unknown,fresh:unknown[],keys:string[]):unknown[]{
  const rows=Array.isArray(old)?[...old]:[];
  for(const candidate of fresh){
    if(!object(candidate))continue;
    const matches=rows.map((r,i)=>object(r)&&sameRecord(r,candidate,keys)?i:-1).filter(i=>i>=0);
    if(matches.length!==1){
      if(!rows.some(r=>JSON.stringify(r)===JSON.stringify(candidate)))rows.push({...candidate});
      continue;
    }
    const index=matches[0],previous=rows[index] as Values,merged={...previous};
    for(const [key,value] of Object.entries(candidate)){
      if(empty(previous[key]))merged[key]=value;
      else if(key==="technologies"&&Array.isArray(value))merged[key]=mergeStrings(previous[key],value);
    }
    rows[index]=merged;
  }
  return rows;
}

export function mergeImportedProfile(old:Values,suggested:Values):Values{
  const next:Values={...old};
  for(const [key,value] of Object.entries(suggested)){
    if(key==="preferences")continue;
    if(key==="skill_categories"&&object(value)){
      const prior=object(old[key])?old[key] as Values:{};
      const categories:Values={...prior};
      for(const [label,items] of Object.entries(value)){
        if(Array.isArray(items))categories[label]=mergeStrings(prior[label],items);
      }
      next[key]=categories;
    }else if(Array.isArray(value)){
      next[key]=structured[key]?mergeRecords(old[key],value,structured[key]):mergeStrings(old[key],value);
    }else if(empty(old[key])&&!empty(value)){
      next[key]=value;
    }
  }
  return next;
}

/** Categories are review metadata; only the flat approved skill list is used for matching. */
export function pruneSkillCategories(data:Values):Values{
  if(!object(data.skill_categories))return data;
  const approved=new Set((Array.isArray(data.skills)?data.skills:[]).map(normalized));
  const categories:Values={};
  for(const [label,items] of Object.entries(data.skill_categories)){
    if(Array.isArray(items)){
      const kept=items.filter(x=>typeof x==="string"&&approved.has(normalized(x)));
      if(kept.length)categories[label]=kept;
    }
  }
  return {...data,skill_categories:categories};
}
