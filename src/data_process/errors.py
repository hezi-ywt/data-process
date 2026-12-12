'''Expected failures exposed by the data processing pipeline.'''


class PipelineError(RuntimeError):
    '''Base class for recoverable pipeline failures.'''


class SourceFileReadError(PipelineError):
    '''The configured source file cannot be read.'''


class ImageDecodeError(PipelineError):
    '''The source bytes are not a supported, decodable image.'''


class ImagePolicyError(PipelineError):
    '''The image violates a configured size, format, or safety policy.'''


class ImageEncodeError(PipelineError):
    '''The standard WebP output cannot be produced.'''


class ObjectStoreError(PipelineError):
    '''An object store operation failed.'''


class ObjectNotFoundError(ObjectStoreError):
    '''The requested key does not exist in the object store.'''


class BlobUploadError(PipelineError):
    '''The processed bytes cannot be stored or verified in object storage.'''


class IdentityConflictError(PipelineError):
    '''Exact identity signals disagree about the target Image Asset.'''


class PersistenceError(PipelineError):
    '''Catalog state could not be written atomically.'''


class LineageCycleError(PersistenceError):
    '''A requested Asset derivation would create a lineage cycle.'''
