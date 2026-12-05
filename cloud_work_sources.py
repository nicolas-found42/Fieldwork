"""Work-management sources with incremental revision or modification cursors."""

from datetime import UTC, datetime

from cloud_adapters import (
    continuation,
    data,
    escaped,
    labeled_body,
    list_option,
    normalized_stamp,
    people,
    person_identity,
    plain_html,
    record,
    rows,
)
from cloud_http import ProviderError

HUBSPOT = "https://api.hubapi.com/crm/v3"
NOTION = "https://api.notion.com/v1"
ASANA = "https://app.asana.com/api/1.0"


HUBSPOT_OBJECTS = {
    "companies": (
        "name",
        "domain",
        "description",
        "industry",
        "website",
        "hs_lastmodifieddate",
    ),
    "contacts": (
        "firstname",
        "lastname",
        "email",
        "company",
        "jobtitle",
        "lastmodifieddate",
    ),
    "deals": (
        "dealname",
        "description",
        "dealstage",
        "pipeline",
        "amount",
        "closedate",
        "hs_lastmodifieddate",
    ),
    "notes": ("hs_note_body", "hs_timestamp", "hs_lastmodifieddate"),
}
HUBSPOT_FOLDERS = {
    "companies": "orgs",
    "contacts": "people",
    "deals": "deals",
    "notes": "docs",
}


def hubspot_pages(request, url, options):
    query = dict(options)
    seen = set()
    while True:
        page = data(request(url, query=query))
        yield from rows(page, "results", required=True)
        after = continuation(page.get("paging", {}).get("next", {}).get("after"), seen)
        if not after:
            return
        query["after"] = after


def _crm_associations(obj, kind):
    return [
        str(row["id"])
        for row in obj.get("associations", {}).get(kind, {}).get("results", [])
        if isinstance(row, dict) and row.get("id") is not None
    ]


def crm_record(settings, kind, obj, companies, contacts, deals, pipelines):
    identity = str(obj["id"])
    props = obj.get("properties", {})
    stamp = (
        obj.get("updatedAt")
        or props.get("lastmodifieddate")
        or props.get("hs_lastmodifieddate")
    )
    org, domain, deal, deal_id = "", "", "", ""
    participants = []
    if kind == "companies":
        title = str(props.get("name") or props.get("domain") or f"Company {identity}")
        org, domain = title, str(props.get("domain") or "")
        body = labeled_body(
            (
                ("Company", title),
                ("Domain", domain),
                ("Industry", props.get("industry")),
                ("Website", props.get("website")),
                ("Description", props.get("description")),
            )
        )
    else:
        company_id = next(iter(_crm_associations(obj, "companies")), "")
        org, domain = companies.get(company_id, ("", ""))
        if kind == "contacts":
            title = " ".join(
                filter(None, (props.get("firstname"), props.get("lastname")))
            )
            organization = org or props.get("company") or ""
            participants = people([{"name": title, "email": props.get("email")}])
            title = title or props.get("email") or f"Contact {identity}"
            org = organization
            body = labeled_body(
                (
                    ("Name", title),
                    ("Role", props.get("jobtitle")),
                    ("Email", props.get("email")),
                    ("Company", organization),
                )
            )
        elif kind == "deals":
            title = str(props.get("dealname") or f"Deal {identity}")
            deal, deal_id = title, identity
            contacts_on_deal = _crm_associations(obj, "contacts")
            participants = [
                contacts[key] for key in contacts_on_deal if key in contacts
            ]
            pipeline_id = props.get("pipeline")
            stage_id = props.get("dealstage")
            pipeline = pipelines.get(pipeline_id, {})
            body = labeled_body(
                (
                    ("Deal", title),
                    ("Company", org),
                    ("Stage", pipeline.get("stages", {}).get(stage_id, stage_id)),
                    ("Pipeline", pipeline.get("label") or pipeline_id),
                    ("Amount", props.get("amount")),
                    ("Close date", normalized_stamp(props.get("closedate"))),
                    ("Description", props.get("description")),
                )
            )
        else:
            title = f"HubSpot note {identity}"
            deal_id = next(iter(_crm_associations(obj, "deals")), "")
            deal = deals.get(deal_id, "")
            contacts_on_note = _crm_associations(obj, "contacts")
            participants = [
                contacts[key] for key in contacts_on_note if key in contacts
            ]
            body = plain_html(props.get("hs_note_body", ""))
    portal = settings.get("portal_id", "")
    singular = {"companies": "0-2", "contacts": "0-1", "deals": "0-3"}.get(kind)
    url = (
        f"https://app.hubspot.com/contacts/{escaped(portal)}/record/{singular}/{escaped(identity)}"
        if portal and singular
        else ""
    )
    return record(
        f"{kind}/{identity}",
        HUBSPOT_FOLDERS[kind],
        title,
        body,
        url=url,
        stamp=stamp,
        org=org,
        deal=deal,
        deal_id=deal_id,
        participants=participants,
        **({"domain": domain} if domain else {}),
    )


def hubspot_associations(kind):
    return {
        "contacts": "companies",
        "deals": "companies,contacts",
        "notes": "companies,contacts,deals",
    }.get(kind, "")


def hubspot_pipelines(request):
    try:
        response = request(f"{HUBSPOT}/pipelines/deals")
    except ProviderError as error:
        if error.status in (403, 404):
            return {}
        raise
    return {
        str(pipeline["id"]): {
            "label": pipeline.get("label", ""),
            "stages": {
                str(stage["id"]): stage["label"]
                for stage in pipeline.get("stages", [])
                if stage.get("id") and stage.get("label")
            },
        }
        for pipeline in rows(response, "results", required=True)
        if pipeline.get("id") and not pipeline.get("archived")
    }


def hubspot_full(request, settings, sync):
    pipelines = hubspot_pipelines(request)
    sync.state["pipelines"] = pipelines
    records = {}
    for kind, properties in HUBSPOT_OBJECTS.items():
        associations = hubspot_associations(kind)
        query = {"properties": ",".join(properties), "limit": 100}
        if associations:
            query["associations"] = associations
        records[kind] = list(hubspot_pages(request, f"{HUBSPOT}/objects/{kind}", query))
    companies = {
        str(item["id"]): (
            item.get("properties", {}).get("name")
            or item.get("properties", {}).get("domain")
            or "",
            item.get("properties", {}).get("domain") or "",
        )
        for item in records["companies"]
    }
    contacts = {
        str(row["id"]): person_identity(
            {
                "name": " ".join(
                    filter(None, (props.get("firstname"), props.get("lastname")))
                ),
                "email": props.get("email"),
            }
        )
        for row in records["contacts"]
        for props in (row.get("properties", {}),)
    }
    deals = {
        str(row["id"]): row.get("properties", {}).get("dealname", "")
        for row in records["deals"]
    }
    seen = set()
    items = [
        (kind, item)
        for kind, group in records.items()
        for item in group
        if item.get("id") is not None and not item.get("archived")
    ]
    for kind, item in sync.track(items, "CRM records"):
        row = crm_record(settings, kind, item, companies, contacts, deals, pipelines)
        sync.add(row)
        seen.add(row["source_id"])
    sync.reconcile(seen)


def hubspot_delta(request, settings, sync, watermark):
    ids = {}
    pipelines = sync.state.get("pipelines", {})
    for kind in HUBSPOT_OBJECTS:
        prop = "lastmodifieddate" if kind == "contacts" else "hs_lastmodifieddate"
        payload = {
            "filterGroups": [
                {
                    "filters": [
                        {
                            "propertyName": prop,
                            "operator": "GTE",
                            "value": str(watermark),
                        }
                    ]
                }
            ],
            "properties": [prop],
            "limit": 200,
        }
        results = []
        seen = set()
        while True:
            page = data(request(f"{HUBSPOT}/objects/{kind}/search", payload=payload))
            if page.get("total", 0) >= 10_000:
                return False
            results.extend(
                str(item["id"])
                for item in rows(page, "results", required=True)
                if item.get("id")
            )
            after = continuation(
                page.get("paging", {}).get("next", {}).get("after"), seen
            )
            if not after:
                break
            payload = {**payload, "after": int(after)}
        ids[kind] = results

    cache = {}

    def get(kind, identity):
        key = kind, identity
        if key not in cache:
            options = {"properties": ",".join(HUBSPOT_OBJECTS[kind])}
            if associations := hubspot_associations(kind):
                options["associations"] = associations
            try:
                cache[key] = data(
                    request(
                        f"{HUBSPOT}/objects/{kind}/{escaped(identity)}", query=options
                    )
                )
            except ProviderError as error:
                if error.status != 404:
                    raise
                cache[key] = {}
        return cache[key]

    items = [(kind, identity) for kind, names in ids.items() for identity in names]
    for kind, identity in sync.track(items, "CRM records"):
        item = get(kind, identity)
        if not item or item.get("archived"):
            sync.remove(f"{kind}/{identity}")
            continue
        companies, contacts, deals = {}, {}, {}
        for company_id in _crm_associations(item, "companies"):
            props = get("companies", company_id).get("properties", {})
            companies[company_id] = (
                props.get("name") or props.get("domain") or "",
                props.get("domain") or "",
            )
        for contact_id in _crm_associations(item, "contacts"):
            props = get("contacts", contact_id).get("properties", {})
            if props:
                contacts[contact_id] = person_identity(
                    {
                        "name": " ".join(
                            filter(
                                None,
                                (props.get("firstname"), props.get("lastname")),
                            )
                        ),
                        "email": props.get("email"),
                    }
                )
        for deal_id in _crm_associations(item, "deals"):
            deals[deal_id] = (
                get("deals", deal_id).get("properties", {}).get("dealname", "")
            )
        sync.add(
            crm_record(settings, kind, item, companies, contacts, deals, pipelines)
        )
    return True


def read_hubspot(request, settings, sync):
    clock = datetime.now(UTC).timestamp()
    watermark = sync.state.get("modified_after")
    if (
        not watermark
        or clock - sync.state.get("audited", 0) >= 3600
        or not hubspot_delta(request, settings, sync, watermark)
    ):
        # Search omits archived records and has a 10,000-result cap. The basic API
        # reconciles deletions and association-only changes without that cap.
        hubspot_full(request, settings, sync)
        sync.state["audited"] = clock
    # Overlap provider indexing delay and timestamps equal to the previous high-water mark.
    sync.state["modified_after"] = int((clock - 300) * 1000)


NOTION_VERSION = "2025-09-03"


def notion_pages(request, endpoint, *, payload=None):
    seen = set()
    after = ""
    while True:
        options = {"page_size": 100}
        if after:
            options["start_cursor"] = after
        kwargs = (
            {"query": options}
            if payload is None
            else {"payload": {**payload, **options}}
        )
        page = data(
            request(
                f"{NOTION}/{endpoint}",
                headers={"Notion-Version": NOTION_VERSION},
                **kwargs,
            )
        )
        yield from rows(page, "results", required=True)
        after = continuation(page.get("next_cursor"), seen)
        if page.get("has_more") and not after:
            raise ProviderError("Notion did not return a continuation token.")
        if not after:
            return


def rich_text(chunks):
    return "".join(
        item.get("plain_text") or item.get("text", {}).get("content") or ""
        for item in chunks
        if isinstance(item, dict)
    )


def notion_blocks(request, parent, visited=None):
    if visited is None:
        visited = set()
    if parent in visited:
        return []
    visited.add(parent)
    result = []
    for block in notion_pages(request, f"blocks/{escaped(parent)}/children"):
        if block.get("archived") or block.get("in_trash"):
            continue
        kind = block.get("type", "")
        value = block.get(kind, {})
        text = rich_text(value.get("rich_text") or value.get("caption") or [])
        if kind == "table_row":
            text = " | ".join(rich_text(cell) for cell in value.get("cells", []))
        if not text:
            text = (
                value.get("title") or value.get("expression") or value.get("url") or ""
            )
        if text:
            prefixes = {
                "heading_1": "# ",
                "heading_2": "## ",
                "heading_3": "### ",
                "bulleted_list_item": "- ",
                "numbered_list_item": "1. ",
                "quote": "> ",
                "to_do": "- [x] " if value.get("checked") else "- [ ] ",
            }
            result.append(prefixes.get(kind, "") + text)
        if (
            kind not in ("child_page", "child_database")
            and block.get("has_children")
            and block.get("id")
        ):
            result.extend(notion_blocks(request, block["id"], visited))
    return result


def notion_title(page):
    for value in page.get("properties", {}).values():
        if value.get("type") == "title":
            return rich_text(value.get("title", []))
    return rich_text(page.get("title", []))


def read_notion(request, settings, sync):
    previous = sync.state.get("pages", {})
    latest = {}
    pages = list(
        notion_pages(
            request,
            "search",
            payload={"filter": {"value": "page", "property": "object"}},
        )
    )
    for page in sync.track(pages, "pages"):
        identity = page.get("id")
        if not identity or page.get("archived") or page.get("in_trash"):
            continue
        version = page.get("last_edited_time", "")
        latest[identity] = version
        if version and previous.get(identity) == version and identity in sync.inventory:
            continue
        try:
            body = "\n\n".join(notion_blocks(request, identity))
        except ProviderError as error:
            if error.status != 404:
                raise
            latest.pop(identity, None)
            continue
        sync.add(
            record(
                identity,
                "plans",
                notion_title(page) or "Notion page",
                body,
                url=page.get("url", ""),
                stamp=version,
            )
        )
    for identity in set(sync.inventory) - set(latest):
        # Search can lag a page share or title update. Check existence before deleting it.
        try:
            page = data(
                request(
                    f"{NOTION}/pages/{escaped(identity)}",
                    headers={"Notion-Version": NOTION_VERSION},
                )
            )
        except ProviderError as error:
            if error.status != 404:
                raise
            page = {"in_trash": True}
        if page.get("in_trash") or page.get("archived"):
            sync.remove(identity)
        else:
            latest[identity] = previous.get(identity, "")
    sync.state["pages"] = latest


def asana_pages(request, endpoint, **params):
    seen = set()
    query = {"limit": 100, **params}
    while True:
        result = data(request(f"{ASANA}/{endpoint}", query=query))
        yield from rows(result, "data", required=True)
        offset = continuation((result.get("next_page") or {}).get("offset"), seen)
        if not offset:
            return
        query["offset"] = offset


ASANA_TASK_FIELDS = (
    "gid,name,notes,completed,due_on,due_at,modified_at,permalink_url,"
    "assignee.name,assignee.email,projects.gid,projects.name,resource_subtype,dependencies.gid,num_subtasks"
)


def asana_children(request, parent, parents, seen):
    if parent in parents:
        return
    parents.add(parent)
    for task in asana_pages(
        request, f"tasks/{escaped(parent)}/subtasks", opt_fields="gid,modified_at"
    ):
        gid = task.get("gid")
        if gid and gid not in seen:
            seen[gid] = task.get("modified_at", "")
            asana_children(request, gid, parents, seen)


def read_asana(request, settings, sync):
    projects = {gid: "" for gid in list_option(settings.get("project_ids"))}
    assigned = []
    if not projects:
        workspace = settings.get("workspace_id")
        workspaces = (
            [workspace]
            if workspace
            else [
                row["gid"]
                for row in asana_pages(request, "workspaces")
                if row.get("gid")
            ]
        )
        for workspace in workspaces:
            projects.update(
                (str(row["gid"]), str(row.get("name") or ""))
                for row in asana_pages(
                    request, f"workspaces/{escaped(workspace)}/projects"
                )
                if row.get("gid")
            )
            assigned.extend(
                asana_pages(
                    request,
                    "tasks",
                    assignee="me",
                    workspace=workspace,
                    opt_fields="gid,modified_at,num_subtasks",
                )
            )
    seen = {}
    previous = sync.state.get("tasks", {}) if sync.state.get("project_fields") == 1 else {}
    previous_memberships = sync.state.get("project_memberships", {})
    memberships = {}
    project_names = {**sync.state.get("project_names", {}), **{key: name for key, name in projects.items() if name}}
    parents = set()
    for project, group in [
        ("", assigned),
        *(
            (
                project,
                asana_pages(
                    request,
                    f"projects/{escaped(project)}/tasks",
                    opt_fields="gid,modified_at,num_subtasks",
                ),
            )
            for project in sorted(projects)
        ),
    ]:
        for task in group:
            identity = task.get("gid")
            if not identity:
                continue
            seen[identity] = task.get("modified_at", "")
            if project:
                memberships.setdefault(identity, set()).add(project)
            if task.get("num_subtasks"):
                asana_children(request, identity, parents, seen)
    missing = set()
    for identity, version in sync.track(seen.items(), "tasks"):
        listed = sorted(memberships.get(identity, ()))
        if (
            version and previous.get(identity) == version and identity in sync.inventory
            and previous_memberships.get(identity, []) == listed
        ):
            continue
        try:
            item = data(
                request(
                    f"{ASANA}/tasks/{escaped(identity)}",
                    query={"opt_fields": ASANA_TASK_FIELDS},
                )
            ).get("data")
        except ProviderError as error:
            if error.status != 404:
                raise
            missing.add(identity)
            continue
        if not isinstance(item, dict):
            raise ProviderError("Asana did not return the requested task.")
        linked = {
            str(project["gid"]): str(project.get("name") or "")
            for project in item.get("projects", []) if project.get("gid")
        }
        project_names.update({key: name for key, name in linked.items() if name})
        project_labels = ", ".join(
            str(project["name"])
            for project in item.get("projects", []) if project.get("name")
        )
        body = labeled_body(
            (
                ("Status", "Complete" if item.get("completed") else "Open"),
                ("Due", item.get("due_at") or item.get("due_on")),
                ("Projects", project_labels),
                ("Notes", item.get("notes")),
            )
        )
        sync.add(
            record(
                identity,
                "docs",
                item.get("name") or "Asana task",
                body,
                url=item.get("permalink_url", ""),
                stamp=item.get("modified_at"),
                participants=people([item.get("assignee")]),
                asana_projects=[
                    {"id": key, "name": project_names.get(key, "")}
                    for key in sorted(set(listed) | (linked.keys() & projects.keys()))
                ],
                asana_dependencies=[
                    str(dependency["gid"]) for dependency in item.get("dependencies", [])
                    if dependency.get("gid")
                ],
                asana_milestone=item.get("resource_subtype") == "milestone",
            )
        )
    sync.reconcile(set(seen) - missing)
    sync.state["tasks"] = {
        identity: version
        for identity, version in seen.items()
        if identity not in missing
    }
    sync.state.update(
        project_fields=1,
        project_memberships={key: sorted(ids) for key, ids in memberships.items() if key not in missing},
        project_names={key: project_names.get(key, "") for key in projects},
    )
