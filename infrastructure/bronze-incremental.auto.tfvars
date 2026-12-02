phase2_glue_jobs = {
  bronze-incremental = {
    enabled = true

    script_key = "artifacts/bronze-incremental/7938a831ad720a703af75a5f2a000fc5896511a5/ceiba_bronze_incremental_job.py"
    zip_key    = "artifacts/bronze-incremental/7938a831ad720a703af75a5f2a000fc5896511a5/ceiba_bronze_incremental_lib.zip"

    worker_type     = "G.1X"
    workers         = 2
    timeout_minutes = 15
  }
}
