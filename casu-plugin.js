/** vendored casu plug-in for blog-api + blog-api-preview + blog: declares local facts only; casu declares policy/gates. generated 2026-12-20 from deploy-budget registry + repo listing (doctor debt batch); type is casu inference, correct it here if wrong. */
export default {
  "project": "blog-api",
  "projects": [
    "blog-api",
    "blog-api-preview",
    "blog"
  ],
  "type": "content",
  "tier": "personal-canonical",
  "traits": [],
  "workpaths": [
    "doctor-core",
    "deploy-routes"
  ],
  "kb": [
    "deploy",
    "manifest",
    "vercel-exit"
  ],
  "doctorChecks": [
    "index",
    "docs",
    "tests",
    "plugin",
    "git-enrollment",
    "discord-git-logging"
  ],
  "locations": {
    "index": "index.md",
    "plugin": "casu-plugin.js",
    "readme": "README.md",
    "tests": "tests/"
  },
  "hosts": {
    "blog-api": {
      "canonical": "api.casuconsulto.click",
      "preview": "blog-api.preview.casuconsulto.click"
    },
    "blog-api-preview": {
      "canonical": "api.casuconsulto.click",
      "preview": "blog-api-preview.preview.casuconsulto.click"
    },
    "blog": {
      "canonical": "blog.casuconsulto.click",
      "preview": "blog.preview.casuconsulto.click"
    }
  },
  "channels": [
    "service"
  ],
  "preview_mode": "manual",
  "rollback": "casu deploy rollback <project> preview (previous known-good, new token); canonical: switch back / previous bundle (casu kb rollback)"
};
