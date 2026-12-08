import {test} from "node:test";
import assert from "node:assert/strict";
import {mergeImportedProfile,pruneSkillCategories} from "./profile-import.ts";

test("imports retain structured rows and existing approved values",()=>{
  const initial={name:"Existing",skills:["React"],experience:[{title:"Developer",company:"Example",start_date:"2024",description:"Reviewed evidence"}],preferred_roles:["Backend"]};
  const suggestions={name:"Different",skills:["react","Redux"],experience:[{title:"Developer",company:"Example",start_date:"2024",end_date:"Present",description:"New evidence"}],projects:[{name:"CRM",technologies:["Node.js","MySQL"],description:"Built APIs"}],skill_categories:{Frontend:["react","Redux"]}};
  const merged=mergeImportedProfile(initial,suggestions);
  assert.equal(merged.name,"Existing");
  assert.deepEqual(merged.skills,["React","Redux"]);
  assert.deepEqual(merged.experience,[{...initial.experience[0],end_date:"Present"}]);
  assert.deepEqual(merged.projects,suggestions.projects);
  assert.deepEqual(merged.preferred_roles,["Backend"]);
  assert.deepEqual(mergeImportedProfile(merged,suggestions),merged);
  assert.deepEqual(pruneSkillCategories({...merged,skills:["Redux"]}).skill_categories,{Frontend:["Redux"]});
});
test("keeps separate employment periods",()=>{
  const old={experience:[{title:"Engineer",company:"Example",start_date:"2020"}]};
  const fresh={experience:[{title:"Engineer",company:"Example",start_date:"2023"}]};
  assert.equal((mergeImportedProfile(old,fresh).experience as unknown[]).length,2);
});
