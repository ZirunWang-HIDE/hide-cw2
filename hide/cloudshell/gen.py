"""Generate the ARM payloads (workflow definition + $connections parameter) for the
five HIDE CRUD Logic Apps, using the real cosmos documentdb managed-connector paths.

Usage: gen.py <cosmosAccount> <connectionResourceId> <managedApiResourceId> <connectionName> <outDir> <location>
"""
import json
import os
import sys

cosmos, conn_id, api_id, conn_name, outdir, loc = sys.argv[1:7]


def enc(v):
    return "@{encodeURIComponent('%s')}" % v


ACCT, DB, COLL = enc(cosmos), enc("hidedb"), enc("hidemetadata")
DOCS = "/v2/cosmosdb/%s/dbs/%s/colls/%s/docs" % (ACCT, DB, COLL)
QUERY_V5 = "/v5/cosmosdb/%s/dbs/%s/colls/%s/query" % (ACCT, DB, COLL)
HOST = {"connection": {"name": "@parameters('$connections')['documentdb']['connectionId']"}}
PK_QUERY = "@{concat('\"', triggerOutputs()?['queries']?['recorderId'], '\"')}"
PK_BODY = "@{concat('\"', triggerBody()?['recorderId'], '\"')}"
ID_QUERY = "@{encodeURIComponent(triggerOutputs()?['queries']?['id'])}"
ID_BODY = "@{encodeURIComponent(triggerBody()?['id'])}"
CT = {"Content-Type": "application/json"}


def wrapper(actions, method="POST"):
    # The Request trigger only accepts POST unless inputs.method pins the verb.  Each HIDE
    # workflow has its own callback URL, so we give it the matching REST verb:
    # create=POST, list=GET, get=GET, update=PUT, delete=DELETE.
    return {
        "$schema": "https://schema.management.azure.com/providers/Microsoft.Logic/schemas/2016-06-01/workflowdefinition.json#",
        "contentVersion": "1.0.0.0",
        "parameters": {"$connections": {"defaultValue": {}, "type": "Object"}},
        "triggers": {"manual": {"type": "Request", "kind": "Http",
                                "inputs": {"method": method, "schema": {}}}},
        "actions": actions,
        "outputs": {},
    }


def resp(name, after, status, body):
    return {name: {"runAfter": {after: ["Succeeded"]}, "type": "Response", "kind": "Http",
                   "inputs": {"statusCode": status, "headers": CT, "body": body}}}


def action(method, path, **extra):
    a = {"runAfter": {}, "type": "ApiConnection",
         "inputs": dict({"host": HOST, "method": method, "path": path}, **extra)}
    return a


flows = {}

# ---- create: POST triggerBody -> CreateDocument_V3 -> 201 triggerBody -------
a = {"Create_document": action("post", DOCS, body="@triggerBody()")}
a.update(resp("Response_created", "Create_document", 201, "@triggerBody()"))
flows["create"] = wrapper(a, "POST")

# ---- list: GET -> QueryDocuments_V5 (SELECT * FROM c) -> 200 body -----------
a = {"Query_documents": action("get", QUERY_V5, queries={"queryText": "SELECT * FROM c"})}
a.update(resp("Response_list", "Query_documents", 200, "@body('Query_documents')"))
flows["list"] = wrapper(a, "GET")

# ---- get: GET ?id=&recorderId= -> GetDocument_V2 -> 200 body ----------------
a = {"Get_document": action("get", DOCS + "/" + ID_QUERY,
                            headers={"x-ms-documentdb-raw-partitionkey": PK_QUERY})}
a.update(resp("Response_document", "Get_document", 200, "@body('Get_document')"))
flows["get"] = wrapper(a, "GET")

# ---- update: PUT body -> ReplaceDocument_V2 -> 200 triggerBody --------------
a = {"Replace_document": action("put", DOCS + "/" + ID_BODY,
                                headers={"x-ms-documentdb-raw-partitionkey": PK_BODY},
                                body="@triggerBody()")}
a.update(resp("Response_updated", "Replace_document", 200, "@triggerBody()"))
flows["update"] = wrapper(a, "PUT")

# ---- delete: DELETE ?id=&recorderId= -> DeleteDocument_V2 -> 200 {"deleted":id}
a = {"Delete_document": action("delete", DOCS + "/" + ID_QUERY,
                               headers={"x-ms-documentdb-raw-partitionkey": PK_QUERY})}
a.update(resp("Response_deleted", "Delete_document", 200,
              {"deleted": "@{triggerOutputs()?['queries']?['id']}"}))
flows["delete"] = wrapper(a, "DELETE")

for op, definition in flows.items():
    arm = {
        "location": loc,
        "properties": {
            "definition": definition,
            "parameters": {"$connections": {"value": {"documentdb": {
                "connectionId": conn_id, "connectionName": conn_name, "id": api_id}}}},
        },
    }
    path = os.path.join(outdir, "wf_%s.json" % op)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(arm, fh)
    print("gen:", path, os.path.getsize(path))
