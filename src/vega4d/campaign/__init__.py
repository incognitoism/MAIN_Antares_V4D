"""Resumable simulation campaigns with featurize-as-you-go (prompt B (a), Phase A).

``plan``     campaign YAML -> ordered list of window tasks
``stream``   hits arriving as a gzip CSV stream -> feature accumulator + QC sample
``runner``   executes tasks (Geant4 binary or fast engine), resumable, with a
             throughput probe, a disk check and a clean stop
``assemble`` feature store + ground truth -> layout-2 trajectory h5 files
"""
