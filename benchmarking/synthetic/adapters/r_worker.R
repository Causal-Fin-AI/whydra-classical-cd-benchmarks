#!/usr/bin/env Rscript
# One native R fit. The Python supervisor enforces time/memory limits and resumes.
args <- commandArgs(trailingOnly = TRUE)
if (length(args) != 2L) stop("Usage: Rscript --vanilla r_worker.R REQUEST_JSON RESULT_JSON")
if (!requireNamespace("jsonlite", quietly = TRUE)) stop("Pinned jsonlite is required")

run_one <- function(request) {
  library <- request$library
  algorithm <- request$algorithm
  jobs <- request$n_jobs
  settings <- request$parameters
  if (is.null(settings)) settings <- list()
  allowed <- c("alpha", "ci_test", "max_cond_vars", "max_path_length", "profile", "selection_bias")
  if (length(setdiff(names(settings), allowed))) stop("Unknown R adapter settings")
  alpha <- if (is.null(settings$alpha)) 0.05 else settings$alpha
  ci_test <- if (is.null(settings$ci_test)) "fisherz" else settings$ci_test
  if (!identical(ci_test, "fisherz")) stop("R benchmark requires the Fisher-Z test")
  if (!is.numeric(alpha) || length(alpha) != 1L || !is.finite(alpha) || alpha <= 0 || alpha >= 1) stop("Invalid alpha")
  if (!is.numeric(jobs) || length(jobs) != 1L || jobs < 1 || jobs > 128 || jobs != as.integer(jobs)) stop("Invalid workers")
  if (!is.null(settings$max_path_length)) stop("These R APIs do not expose a path-length limit")
  depth <- if (is.null(settings$max_cond_vars)) Inf else settings$max_cond_vars
  if (!is.numeric(depth) || length(depth) != 1L || depth < 0 || (is.finite(depth) && depth != as.integer(depth))) stop("Invalid conditioning limit")
  if (algorithm == "PC" && !is.null(settings$selection_bias)) stop("selection_bias does not apply to PC")
  seed <- request$seed
  if (!is.numeric(seed) || length(seed) != 1L || seed < 0 || seed > .Machine$integer.max || seed != as.integer(seed)) stop("Invalid R seed")
  set.seed(seed)
  path <- if (is.null(request$data_csv_path)) request$data_path else request$data_csv_path
  if (!grepl("\\.csv$", path)) stop("R adapter requires the generated CSV twin")
  header <- if (is.null(request$csv_header)) TRUE else request$csv_header
  data <- read.csv(path, header = header, check.names = FALSE)
  if (!all(vapply(data, is.numeric, logical(1))) || nrow(data) < 2 || ncol(data) < 2 || any(!is.finite(as.matrix(data)))) stop("Expected a finite numeric table")
  nodes <- if (is.null(request$nodes)) names(data) else unlist(request$nodes, use.names = FALSE)
  if (length(nodes) != ncol(data) || anyDuplicated(nodes)) stop("Invalid node labels")
  if (header && !identical(names(data), nodes)) stop("CSV columns differ from the requested node order")
  names(data) <- nodes
  needed <- switch(library, pcalg = c("pcalg", "graph"), `bnlearn-r` = "bnlearn",
                   parallelpc = c("ParallelPC", "pcalg", "graph", "parallel"), stop("Unknown R library"))
  needed <- c(needed, "cli")
  for (package in needed) if (!requireNamespace(package, quietly = TRUE)) stop(paste("Missing package", package))
  if (library == "parallelpc") {
    # ParallelPC 1.2 calls exported pcalg and parallel helpers by unqualified name.
    suppressPackageStartupMessages(library(pcalg))
    suppressPackageStartupMessages(library(parallel))
  }
  # cli 3.6.6 exposes CLOCK_MONOTONIC through this registered native routine.
  clock <- getDLLRegisteredRoutines("cli")$.Call[["clic_get_time"]]
  fit_clock <- "CLOCK_MONOTONIC (cli registered routine clic_get_time)"
  parallel_build <- NULL
  if (library == "pcalg") {
    dll <- getLoadedDLLs()[["pcalg"]][["path"]]
    mac <- identical(Sys.info()[["sysname"]], "Darwin")
    command <- Sys.which(if (mac) "otool" else "ldd")
    linkage <- if (nzchar(command)) system2(command, c(if (mac) "-L", shQuote(dll)), stdout = TRUE, stderr = TRUE) else character()
    openmp <- any(grepl("lib(gomp|omp|iomp)", linkage))
    parallel_build <- list(openmp_linked = openmp, shared_library = basename(dll), linkage = linkage)
    if (jobs > 1 && !openmp) stop("This pcalg build has no verified OpenMP runtime; numCores would be ignored")
  }
  start_unix <- as.numeric(Sys.time())
  start_monotonic <- .Call(clock)
  details <- list(requested_jobs = jobs, seed = seed, parameters = settings, warmups = 0)
  details$parallel_build <- parallel_build
  cluster <- NULL
  on.exit(if (!is.null(cluster)) parallel::stopCluster(cluster), add = TRUE)
  if (library == "bnlearn-r") {
    if (algorithm != "PC") stop("bnlearn R adapter only supports PC")
    if (jobs > 1) {
      cluster <- parallel::makePSOCKcluster(jobs)
      parallel::clusterSetRNGStream(cluster, seed)
    }
    fit <- bnlearn::pc.stable(data, cluster = cluster, test = "zf", alpha = alpha,
                             max.sx = if (is.finite(depth)) depth else NULL,
                             debug = FALSE, undirected = FALSE)
    matrix <- bnlearn::amat(fit)
    kind <- "cpdag"
    details$native_backend <- "R PSOCK processes"
    details$ci_tests <- NULL
  } else if (library == "parallelpc") {
    if (!(algorithm %in% c("PC", "FCI", "RFCI"))) stop("Unsupported ParallelPC algorithm")
    if (!is.null(settings$selection_bias)) stop("ParallelPC has no selection-bias switch")
    # The upstream parallel entry points require at least two workers.
    method <- paste0(tolower(algorithm), if (jobs == 1) "_stable" else "_parallel")
    options <- list(suffStat = list(C = stats::cor(data), n = nrow(data)),
                    indepTest = pcalg::gaussCItest, alpha = alpha, labels = nodes, m.max = depth)
    if (jobs > 1) options$num.cores <- jobs
    if (algorithm == "FCI") options$pdsep.max <- depth
    fit <- do.call(getExportedValue("ParallelPC", method), options)
    kind <- if (algorithm == "PC") "cpdag" else "pag"
    matrix <- if (kind == "cpdag") as(fit@graph, "matrix") else fit@amat
    details$native_function <- paste0("ParallelPC::", method)
    details$native_backend <- if (jobs == 1) "sequential" else "parallel skeleton batches of at least 100 edge tests"
    details$ci_tests_by_order <- fit@n.edgetests
  } else {
    stat <- list(C = stats::cor(data), n = nrow(data))
    options <- list(suffStat = stat, indepTest = pcalg::gaussCItest,
                    alpha = alpha, labels = nodes, verbose = FALSE)
    if (algorithm != "FCI+") {
      options$skel.method <- "stable.fast"
      options$numCores <- jobs
      options$m.max <- depth
    }
    selection <- if (is.null(settings$selection_bias)) TRUE else settings$selection_bias
    if (algorithm == "PC") {
      fit <- do.call(pcalg::pc, c(options, list(conservative = FALSE, maj.rule = FALSE, solve.confl = FALSE)))
      matrix <- as(fit@graph, "matrix")
      kind <- "cpdag"
    } else if (algorithm %in% c("FCI", "CFCI")) {
      fit <- do.call(pcalg::fci, c(options, list(type = "normal", pdsep.max = depth,
                       rules = rep(TRUE, 10), doPdsep = TRUE, biCC = FALSE,
                       conservative = algorithm == "CFCI", maj.rule = FALSE, selectionBias = selection)))
      matrix <- fit@amat
      kind <- "pag"
    } else if (algorithm == "RFCI") {
      if (!is.null(settings$selection_bias)) stop("pcalg RFCI has no selection-bias switch")
      fit <- do.call(pcalg::rfci, c(options, list(rules = rep(TRUE, 10), conservative = FALSE, maj.rule = FALSE)))
      matrix <- fit@amat
      kind <- "pag"
    } else if (algorithm == "FCI+") {
      if (jobs != 1 || is.finite(depth)) stop("pcalg FCI+ is sequential and has no depth limit")
      fit <- do.call(pcalg::fciPlus, c(options, list(selectionBias = selection)))
      matrix <- fit@amat
      kind <- "pag"
    } else stop("Unsupported pcalg algorithm")
    details$native_backend <- if (algorithm == "FCI+") "sequential" else "OpenMP threads only for unconditional skeleton tests; conditional tests and orientation sequential"
    details$ci_tests_by_order <- if ("n.edgetests" %in% slotNames(fit)) fit@n.edgetests else NULL
    details$ci_tests_pdsep_by_order <- if ("n.edgetestsPDSEP" %in% slotNames(fit)) fit@n.edgetestsPDSEP else NULL
  }
  elapsed <- .Call(clock) - start_monotonic
  ended <- as.numeric(Sys.time())
  if (isTRUE(request$capture_native_graph)) {
    saveRDS(matrix, "native-graph.rds")
    convention <- if (kind == "pag") "pcalg column endpoint: 1 circle, 2 arrow, 3 tail" else "R adjacency: row to column"
    jsonlite::write_json(list(fit_seconds = elapsed, fit_clock = fit_clock, fit_started_at_unix = start_unix,
                              fit_ended_at_unix = ended, convention = convention, file = "native-graph.rds"),
                         "native-fit.json", auto_unbox = TRUE, digits = NA)
  }
  matrix <- matrix[nodes, nodes, drop = FALSE]
  if (any(diag(matrix) != 0)) stop("Output graph has self edges")
  edges <- list()
  marks <- c("circle", "arrow", "tail")
  for (i in seq_len(length(nodes) - 1L)) for (j in seq.int(i + 1L, length(nodes))) {
    a <- matrix[i, j]; b <- matrix[j, i]
    if (a == 0 && b == 0) next
    if (kind == "cpdag") {
      if (!(a %in% 0:1 && b %in% 0:1)) stop("Unexpected CPDAG adjacency")
      left <- if (a == 0) "arrow" else "tail"
      right <- if (b == 0) "arrow" else "tail"
    } else {
      if (!(a %in% 1:3 && b %in% 1:3)) stop("Unexpected PAG endpoint")
      # pcalg stores the mark at the column node, unlike causal-learn.
      left <- marks[[b]]; right <- marks[[a]]
    }
    edges[[length(edges) + 1L]] <- list(source = nodes[[i]], target = nodes[[j]],
                                     source_endpoint = left, target_endpoint = right)
  }
  details$r_version <- R.version.string
  details$packages <- setNames(lapply(needed, function(p) as.character(utils::packageVersion(p))), needed)
  details$fit_scope <- "correlation/preparation, worker startup and one search; excludes CSV loading and package imports"
  details$fit_clock <- fit_clock
  list(status = "ok", graph = list(nodes = nodes, edges = edges, kind = kind),
       fit_seconds = unname(elapsed), fit_started_at_unix = start_unix,
       fit_ended_at_unix = ended, details = details)
}

result <- tryCatch(run_one(jsonlite::fromJSON(args[[1]], simplifyVector = FALSE)),
                   error = function(error) list(status = "failed", error = conditionMessage(error), stage = "adapter"))
temporary <- paste0(args[[2]], ".tmp")
jsonlite::write_json(result, temporary, auto_unbox = TRUE, pretty = TRUE, null = "null", digits = NA)
if (!file.rename(temporary, args[[2]])) stop("Could not save the result atomically")
