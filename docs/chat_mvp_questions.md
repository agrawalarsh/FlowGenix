# Chat MVP Question Set

Use this list as acceptance criteria for the graph-only chatbot MVP.

1. Who produces PFC8A.RBILLIM1?
2. Who consumes PFC82.RBILLIE?
3. Show upstream path for PFC8A.RBILLIM1 at depth 3.
4. Why is PFC82.RBILLIE showing SOURCE at depth 4?
5. What changes when depth increases from 4 to 5 for PFC8A.RBILLIM1?
6. List lowest-level children for PFC8A.RBILLIM1.
7. Give me a summary of the current graph.
8. Which program writes IFC8A.RBILLIS?
9. Is PFCX7.SAANACCT.VSAM.CLUSTER source-fed or program-produced?
10. Which datasets are direct inputs to DC08C881 in current depth?
11. Which datasets are direct outputs of DC08C822?
12. Show one example lineage chain ending at PFC8A.RBILLIM1.
13. Why do I see multiple path rows for one target dataset?
14. What is the difference between producer and consumer in this graph?
15. For PFC8A.RBILLIM1, how many unique leaves are present?

## Expected Response Format

- Answer: one concise sentence.
- Evidence: up to 3 edge-style facts or summary markers.
- Suggestions: up to 3 follow-up prompts.
- Context: dataset and depth used for the answer.
