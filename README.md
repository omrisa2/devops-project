# devops-project

A reading-list CRUD API in FastAPI, delivered by a CI/CD pipeline on GitHub Actions.
Built as the final project of a DevOps course, following the guidelines at
https://www.yuval.guide/project/devops-project/

## Architecture

How a change reaches production:

```mermaid
flowchart LR
    dev(["Developer"]) -->|"push to a branch"| br["branch.yml<br/>lint, unit tests"]
    dev -->|"pull request to main"| pr["pr.yml<br/>lint, unit tests, image build,<br/>integration tests, security scans"]
    pr -->|"6 required checks<br/>+ reviewer approval"| mg["merge into main"]
    mg --> ip["image-push<br/>tag = merge commit SHA"]
    ip --> hub[("Docker Hub<br/>private repository")]
    ip --> stg["staging<br/>deploy + smoke test"]
    stg -->|"reviewer approval"| prod["production<br/>deploy + smoke test"]
    rb["rollback.yml<br/>by hand, an earlier SHA"] -.-> stg
    rb -.-> prod
    stg -.->|"result"| slack(["Slack"])
    prod -.->|"result"| slack
```

Where it runs:

```mermaid
flowchart LR
    subgraph aws["AWS, us-west-2"]
        iam["IAM role<br/>trusts only the staging and<br/>production environments"]
        subgraph vpc["VPC: 2 AZs, public + private subnets, NAT gateway"]
            subgraph eks["EKS cluster"]
                subgraph stgns["namespace: staging"]
                    lb1["load balancer"] --> app1["FastAPI, 2 pods"] --> db1[("PostgreSQL")]
                end
                subgraph webns["namespace: web (production)"]
                    lb2["load balancer"] --> app2["FastAPI, 2 pods"] --> db2[("PostgreSQL")]
                end
            end
        end
    end
    tf["Terraform<br/>run locally, state in S3"] -->|"creates"| aws
    gh["GitHub Actions<br/>deploy.yml"] -->|"OIDC token"| iam
    gh -->|"kubectl apply -k<br/>with short-lived credentials"| eks
    hub[("Docker Hub")] -.->|"same image"| app1
    hub -.->|"same image"| app2
    users(["Users"]) -->|"HTTP"| lb2
```

Terraform runs from a workstation, not from the pipeline. The pipeline stores no AWS
key: each deploy job trades a GitHub OIDC token for short-lived credentials. Each
namespace has its own load balancer and its own PostgreSQL, which has no persistent
volume, so its data is lost when the pod restarts. The cluster costs money by the hour,
so it is created at the start of a work session and destroyed at its end.

## The API

One resource, the book: `id`, `title`, `author`, `year`, `read`.
`title` and `author` are required; `year` and `read` are optional (`read` is `false` by default).

| Method and path      | Does                |
|----------------------|---------------------|
| `POST /books`        | creates a book      |
| `GET /books`         | lists every book    |
| `GET /books/<id>`    | reads one book      |
| `PUT /books/<id>`    | replaces one book   |
| `DELETE /books/<id>` | deletes one book    |
| `GET /healthz`       | says the app is up  |
| `GET /docs`          | interactive API docs |

Books are stored in PostgreSQL when `DATABASE_URL` is set, and in memory otherwise
(the unit tests use memory).

## Run it locally

    python3 -m venv .venv
    source .venv/bin/activate
    pip install -r requirements.txt -r requirements-dev.txt
    uvicorn app.main:app --reload

The interactive API docs are at http://127.0.0.1:8000/docs
On a deployed environment, the same page is at `/docs` on its load balancer's address.

## Run the tests and the checks

    pytest --cov                   # the unit tests; fails below 75% coverage
    ruff check .                   # lint
    ruff format --check .          # formatting
    mypy                           # types
    bandit -r app                  # security: risky patterns in the code
    pip-audit -r requirements.txt  # security: known vulnerabilities in the requirements

The settings are in `pyproject.toml`. The same checks run on every push
(`branch.yml`) and on every pull request (`pr.yml`), on Python 3.13 and 3.14.
On a pull request, the `security` job also runs Bandit, pip-audit, the dependency
review, and Trivy on the built image (fixable HIGH and CRITICAL findings fail it).

To run them before each commit, once after cloning:

    pre-commit install

From then on, a failing check stops `git commit`.

## Run the integration tests

The tests in `integration/` call a running app over HTTP, with PostgreSQL behind it.
Plain `pytest` does not collect them. To run them locally:

    docker build -t devops-project:pr .
    docker run -d --name it-db -e POSTGRES_USER=books -e POSTGRES_PASSWORD=local \
        -e POSTGRES_DB=books -p 5432:5432 postgres:18
    until docker exec it-db pg_isready -U books; do sleep 1; done
    docker run -d --name it-app --network host \
        -e DATABASE_URL=postgresql://books:local@localhost:5432/books devops-project:pr
    until curl -fsS http://localhost:8000/healthz; do sleep 1; done
    pytest integration -v
    docker rm -f it-app it-db

`BASE_URL` points the tests at another address (default `http://localhost:8000`).
On a pull request, `integration-tests` runs them against the image from `image-build`.

## The pipeline

| Workflow       | Runs on                             | Jobs                                                          |
|----------------|-------------------------------------|---------------------------------------------------------------|
| `branch.yml`   | a push to any branch but `main`     | lint, unit-tests                                              |
| `pr.yml`       | a pull request to `main`            | lint, unit-tests → image-build → integration-tests, security  |
| `merge.yml`    | a merge into `main`                 | image-push → staging → production                             |
| `rollback.yml` | by hand (Actions → Rollback)        | check-tag → rollback                                          |
| `deploy.yml`   | called by `merge.yml` and `rollback.yml` | deploy → smoke-test → notify                             |

`main` is protected: every change reaches it through a pull request with an approval,
and the pull request checks (lint, unit-tests, image-build, integration-tests, security)
must pass.

CodeQL scans every pull request and `main`, and push protection blocks a push that
contains a known secret. Dependabot opens weekly pull requests that bump the pinned
versions (`.github/dependabot.yml`).

## Deployments

The app runs on EKS. Each GitHub environment deploys to its own namespace, with its
own PostgreSQL and its own load balancer:

| Environment  | Namespace | Deploys                                                     |
|--------------|-----------|-------------------------------------------------------------|
| `staging`    | `staging` | right after `image-push`                                    |
| `production` | `web`     | after every staging job passed, once a reviewer approves it |

Each environment's address is in the run's Summary and in its Slack message; add `/docs` to it for the API docs.

Both environments accept only `main`. The image is tagged with the merge commit's SHA,
and the same image goes to staging and then to production. The pipeline reaches AWS
through OIDC, with no stored AWS key: the role trusts only jobs that run in these
two environments.

To roll back, find an earlier merge commit (each one is an image tag):

    git log --first-parent --format='%H %s' -5 main

Then Actions → Rollback → Run workflow, with that full SHA and the environment.
A rollback runs the same deploy and smoke test, and production still waits for an approval.
A deploy or a rollback keeps the load balancer's address: only the pods behind it are replaced.

Every deployment, merge or rollback, posts its result to a Slack channel through an
incoming webhook (the secret `SLACK_WEBHOOK_URL`). A failure to post does not fail
the deployment.
