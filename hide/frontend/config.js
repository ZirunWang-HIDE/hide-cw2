// HIDE - runtime configuration template (no secrets committed to Git).
// For a fully deployed Azure environment, cloudshell/mkassets.py generates config.js
// with the Logic App SAS URLs, Function key, Translator key and CQA key and uploads
// it to $web/config.js. The Azure DevOps pipeline intentionally never overwrites
// the live $web/config.js with this template.
window.HIDE_CONFIG = {
  endpoints: {
    create: "",       // POST   Logic App "hide-api-create" trigger URL
    list: "",         // GET    Logic App "hide-api-list" trigger URL
    get: "",          // GET    Logic App "hide-api-get" trigger URL (&id=...&recorderId=... appended)
    update: "",       // PUT    Logic App "hide-api-update" trigger URL
    remove: "",       // DELETE Logic App "hide-api-delete" trigger URL (&id=...&recorderId=... appended)
    uploadIntent: ""  // POST   Function /api/upload-intent?code=...
  },
  functionBase: "",
  functionKey: "",
  // Auth gateway base URL. Defaults to the Cloud Function gateway when blank;
  // set to "http://127.0.0.1:5000/api" to use the local Flask backend, or switch
  // at runtime in the login dialog / Settings tab (persisted in localStorage).
  authBase: "",
  translator: {
    endpoint: "https://api.cognitive.microsofttranslator.com",
    key: "",
    region: "francecentral",
    to: "zh-Hans"
  },
  qna: {
    endpoint: "",
    key: "",
    projectName: "hide-helper",
    deploymentName: "production"
  }
};
