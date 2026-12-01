# A job, end to end

What happens between a user clicking *Submit* in QGIS and the results
appearing as layers — and which component does each part. Each step links to
the page that details it.

```mermaid
sequenceDiagram
    participant Q as QGIS plugin
    participant G as Gateway
    participant DB as database
    participant D as Daemon
    participant O as OsmotiC
    participant C as cORIUm

    Q->>G: POST /jobs (configuration)
    G->>DB: job row, submitted
    G-->>Q: 201, job id
    D->>DB: claims the job
    D->>O: new_job, then prepare
    O->>DB: reads the input datasets
    D->>O: execute
    O->>C: one run over the period
    O-->>D: progress, checks for abort
    D->>DB: task status and progress
    D->>O: post
    O->>DB: one result dataset per variable
    D->>DB: job completed
    G-->>Q: status events until completed
    Q->>G: GET /datasets/... (results)
```

## 1. Data in

The user uploads their datasets from the plugin's **Inputs** and **Observations**
tools: rasters, shapefiles, CSV tables, or folders of radar precipitation files. Gateway
receives the file and Datastore imports it into its own table, owned by the
user, under a category that says which job input it can fill, and used as
an **input** (data a job runs on) or an **observation** (what a model is compared
with, e.g. an observed velocity), as the category's catalog entry says.

→ [Datastore: data import](hydrorisk://datastore/data_import/) ·
[Gateway: datasets](hydrorisk://gateway/using_the_api/#Datasets)

## 2. The job is set up and submitted

The plugin's **Simulation** wizard builds the job configuration from the catalogs
the platform publishes: a name, the dataset for each input (elevation, land
use, precipitation, …), the solver settings, the results to keep, and the
area and period. Gateway checks the name and that every input is one of the
user's datasets, gives the job its id, and records it as `submitted`.

→ [OsmotiC: job configuration](hydrorisk://osmotic/configuration/) ·
[Gateway: the life of a job](hydrorisk://gateway/using_the_api/#The-life-of-a-job)

## 3. The daemon runs it

Within a second, the daemon claims the job and hands it to a free worker
process, which runs OsmotiC's three tasks:

1. **prepare** reads every input dataset through Datastore, clipped to the
   area, fits them onto the grid of the elevation model, and writes the
   simulation's input file;
2. **execute** runs cORIUm once over the period: the rain and the point
   inflows change within the run, as the input file's roadmap says. It
   reports progress at each output time and stops if the user aborts;
3. **post** stores the requested results (the job's `save.results`) as raster
   datasets, owned by the user and linked to the job: **simulations**, each in the
   category of the quantity it holds (`height`, `discharge_x`, `height_max`, …).

The daemon records each task's status and progress in the database.

→ [Daemon: job lifecycle](hydrorisk://daemon/job_lifecycle/) ·
[OsmotiC: workflow](hydrorisk://osmotic/workflow/) ·
[cORIUm: input file format](hydrorisk://corium/input_format/)

## 4. Following, pausing, aborting, resubmitting

The plugin's **Job Monitor** follows the jobs live (server-sent events from
Gateway, which reads the status the daemon writes). A pause or an abort
reaches the running worker through the database and stops it within a couple
of seconds, between two solver time steps. A **paused** job frees its worker
and keeps its state in the job folder's `run/` — cORIUm saves it, OsmotiC
records where the run stopped — so **Resume** continues where it stopped. An
abort keeps nothing: `run/` is removed, by the daemon for a running job, by
Gateway for a paused or queued one. A resubmitted job re-runs only the
tasks that did not complete, from their start.

→ [Daemon: job lifecycle](hydrorisk://daemon/job_lifecycle/) ·
[OsmotiC: pause and resume](hydrorisk://osmotic/workflow/#Pause-and-resume) ·
[cORIUm: stopping a run](hydrorisk://corium/functions/public_api/#Stopping-a-run-and-continuing-it)

## 5. Results out

The results are datasets like any other: listed in the **Results** tool
(under *Simulations*), loaded as layers, stepped through in **Explore raster**,
read at gauges with **Extract timeserie from point**, usable as inputs of another
job where it takes them (an inversion's recovered bed as an elevation). Deleting the job deletes them too, and its folder on the server.

A job can keep its results as files on the server instead, for large results or
to read them outside QGIS: the job settings' **Advanced** section (**Store
results**, `save.as = "file"`). `post` then writes an HDF5 file per result in the
job folder, not datasets; Gateway serves them and the **Results** tool's
**Download files** saves them.

→ [OsmotiC: outputs](hydrorisk://osmotic/outputs/) ·
[Gateway: results as files](hydrorisk://gateway/using_the_api/#The-life-of-a-job)

## Another workflow: bathymetry inversion

A job's **workflow** (`job.workflow`) says what it computes. In QGIS, the plugin's
*Simulation* tool makes simulations and its *Bathymetry inversion* tool inversions (the
latter only in the full version of the plugin). A *hydraulic simulation* runs
prepare → execute → post as above. A
*bathymetry inversion* runs **prepare → inverse → post**. It recovers the bed of a
river reach from an observed surface velocity (two rasters, `velocity_x` and
`velocity_y`, plus optionally the water surface elevation), starting from a prior
elevation model, with the drains as the inflow.

`inverse` runs cORIUm repeatedly to a steady state, correcting the bed between
runs until the simulated velocity matches the observed one. The results are the
bed, the steady state and the misfit at each iteration, stepped through in the
Timeserie Explorer, and the recovered bed as an elevation dataset for a follow-up
simulation. The daemon picks the tasks from the kind; Gateway, the monitor and
pause/resume work the same.

→ [OsmotiC: bathymetry inversion](hydrorisk://osmotic/inversion/)
