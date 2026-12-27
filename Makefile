.PHONY: install ingest api ui web eval leaks review agent-eval report access accounts \
	public-setup public public-invite public-access public-accounts public-pack test clean

install:
	python3 -m venv .venv
	.venv/bin/pip install --upgrade pip
	.venv/bin/pip install -r requirements.txt
	@echo ""
	@echo "Done. Next:  cp .env.example .env"

ingest:
	.venv/bin/python scripts/ingest.py

api:
	.venv/bin/uvicorn app.main:app --reload --port 8001

web:
	cd web && npm install --no-audit --no-fund && npm run dev

ui:
	.venv/bin/streamlit run ui/streamlit_app.py

eval:
	.venv/bin/python eval/run_eval.py

leaks:
	.venv/bin/python eval/leak_check.py

agent-eval:
	.venv/bin/python eval/agent_eval.py

review:
	.venv/bin/python -m app.agent $(DOC) $(if $(AS),--user $(AS))

access:
	.venv/bin/python -m app.accounts access $(EMAIL) $(ROLE)

accounts:
	.venv/bin/python -m app.accounts list

# A version other people can use, with its own data: see scripts/public.py
public-setup:
	.venv/bin/python scripts/public.py setup

public:
	.venv/bin/python scripts/public.py run $(URL)

public-invite:
	@.venv/bin/python scripts/public.py invite

public-access:
	@.venv/bin/python scripts/public.py access $(EMAIL) $(ROLE)

public-accounts:
	@.venv/bin/python scripts/public.py list

public-pack:
	.venv/bin/python scripts/public.py pack

report:
	bash eval/report.sh

test:
	.venv/bin/pytest -q

clean:
	rm -rf data/processed/* && touch data/processed/.gitkeep
