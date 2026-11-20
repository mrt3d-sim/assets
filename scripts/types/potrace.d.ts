declare module "potrace" {
  export interface PotraceOptions {
    turdSize?: number;
    alphaMax?: number;
    optCurve?: boolean;
    optTolerance?: number;
    threshold?: number;
    blackOnWhite?: boolean;
  }
  export class Potrace {
    constructor(options?: PotraceOptions);
    loadImage(target: Buffer | string, callback: (err: Error | null) => void): void;
    getPathTag(fillColor?: string): string;
  }
}
