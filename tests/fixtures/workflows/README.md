# Historical agentic workflow fixture

`agentic-workflow-pre-operational.json` comes from commit
`0235231d91b6ffecee0a4b6ee941910bd918b10b`, immediately before the operational
Groq and Docker template replaced the legacy workflow at the repository path.
The historical patch, routing, and JavaScript tests use this fixture.
`test_operational_workflow_template.py` checks the current template separately.
