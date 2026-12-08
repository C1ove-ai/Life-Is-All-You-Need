<p align="center"><a href="./README.en.md"><strong>EN</strong></a> &nbsp; / &nbsp; <a href="./README.md">CN</a></p>

<h1 align="center">Life Is All You Need</h1>
<p align="center"><em>Teach AI your craft. Take back your time.</em></p>

## Our vision

### 1. Put the benefits of AI within everyone's reach.

Everyone knows how to do something well. Far fewer people know how to design a benchmark, write a skill, or build an agent workflow they can trust with their own work. We want to lower that barrier. Tell us how you do the job and how you know it's done well. We help turn that experience into a workflow an agent can learn, carry out, and be tested on.

### 2. Hand repetitive work to an agent and take back your time.

Measuring AI by how much more work we can fit into a day misses something we care about: having a choice about how to spend that day. Fewer hours on the same draining task can mean more time with family, a chance to do something you love, or a whole afternoon with nothing planned. That freedom is one of the reasons technological progress matters.

### 3. Let people in every field define what good work looks like.

We want to build an open benchmark community where anyone can turn a familiar task or a hard-won method into something others can use, verify, and improve. A good way of working deserves to travel beyond one desk, company, or profession. As more people share what they know, we can spend less time rediscovering the same things and more time creating.

---

## Download the workbench and start an interview

1. **Download the source.** [Download the source ZIP](https://github.com/C1ove-ai/Life-Is-All-You-Need/archive/refs/heads/main.zip) or choose **Code → Download ZIP** on the repository home page. Extract the archive and open a terminal in the folder containing `easybench/` and this README.
2. **Start the workbench.** Install Python 3.10 or newer, then run the command below. The workbench uses the Python standard library and opens in your browser. On Windows you can also double-click `启动访谈.cmd` in the project folder.

   ```sh
   python -m easybench --open
   ```

   If your interpreter is named `python3`, use `python3 -m easybench --open`.

3. **Connect a model.** Choose **EN** in the workbench. New interviews use English system prompts for the interviewer, Skill Maker, and Benchmark Maker. Quotes from participants remain in their original language. Open **Model settings** at the top right. Enter the service's API base URL, model ID, and API key if required. Test the connection and save. You can use a cloud service with OpenAI-compatible Chat Completions and JSON output, or run Ollama or LM Studio on the same machine as the workbench. Interviews are stored locally. The model service you choose receives the material it needs for inference. [Model setup guide in Chinese](docs/model-setup.md)
4. **Describe one real job.** Start an interview. Start with a file, spreadsheet, or message you recently delivered. The interviewer follows up on what you actually said, including what you checked, which decisions you made, and how you handled exceptions. Saving an answer records your words before requesting the next question.

To delete an interview, select it in the sidebar, choose the delete action, and confirm the interview name. This removes the selected version. Existing follow-up interviews remain available. If the connection drops during deletion, the workbench checks the record again. If it still cannot confirm deletion, the record stays in the list and a message asks you to reopen it.

![An interview about choir attendance, showing the next question and a draft answer](docs/images/workbench-example-en.png)

The download includes the original project logo. Select the logo, project name, or Home icon at the top right to return to the homepage in the current language. The project name and Home icon also work if the logo file is missing.

## Hand the job to a fresh agent

In the repository's **fictional choir attendance example**, the person on duty delivers an attendance CSV and sends the conductor a count of regular members present. If a singer hasn't signed in and the section leader hasn't confirmed their attendance, the coordinator marks that row “pending confirmation” and finishes the other rows. That one detail changes both what the new agent should do and what the evaluator should check.

| Role | What it does in this example |
| --- | --- |
| Interviewer | Asks how the coordinator filled in an unconfirmed row and saves the answer with its source. |
| Skill Maker | Writes the instructions for filling in each column, deciding whom to count, and checking the deliverables. |
| Benchmark Maker | Checks the tutorial against the interview, supplies fresh rosters and attendance reports, and describes acceptable results and how to verify them. |

![Example handoff showing the material for the new agent and the evaluator](docs/images/handoff-example.png)

Generate the handoff package when you are ready. Give the **agent tutorial and exercises** ZIP to a fresh agent. Keep the **full package** for evaluation. For the choir example, you can give the agent this assignment:

> Read `agent/TUTORIAL.md`. Complete the first task in `practice/tasks.json` and return the attendance CSV and the headcount message for the conductor.

Open `evaluator/benchmark.json` in the full package to check the results and scoring criteria. If the agent counted an unconfirmed singer as present, return to the original interview, continue it from trial feedback, and describe the mistake. You can then generate a revised tutorial and exercises.

Explore the example in Chinese: [Read the tutorial](examples/choir/TUTORIAL.md) · [Get the tutorial ZIP](examples/choir/agent-tutorial.zip) · [Inspect the tasks and scoring criteria](examples/choir/benchmark.json)

## Beta testing and community

During the private beta, practitioners in computing, mathematics, art and design, and accounting tried the workbench. They gave us positive feedback on the current version and told us they were looking forward to what comes next.

We'll keep improving the system and building a community where people across professions can learn from one another. In [this repository's Issues](https://github.com/C1ove-ai/Life-Is-All-You-Need/issues), you're welcome to share a method you use, a judgment call that others often miss, or a case that shows what a good result looks like in your field. We hope these conversations help people shape how technology develops in their own industries and put it to work for their communities. We welcome your feedback: charlie.wang@infron.ai
